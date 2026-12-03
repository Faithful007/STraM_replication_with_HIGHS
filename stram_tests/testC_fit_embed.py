"""Test C steps 3-5: train a small ReLU network on (plan state, scenario) -> second-stage cost,
embed it as mixed-integer constraints in a STraM model, solve with HiGHS, save the resulting plan.
usage: python testC_fit_embed.py <out_plan_name> plan1 plan2 ...
"""
import sys, time, os, glob, pickle, itertools; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stramlib import *
import numpy as np
from sklearn.neural_network import MLPRegressor
out_name, plans = sys.argv[1], sys.argv[2:]
HID = int(os.environ.get('HID', '8')); L2 = float(os.environ.get('L2', '0.01'))
S9 = ['OO', 'OB', 'OP', 'BO', 'BB', 'BP', 'PO', 'PB', 'PP']; LEV = {'O': -1.0, 'B': 0.0, 'P': 1.0}
GREEN = {'Road': ['Battery', 'Hydrogen'], 'Rail': ['Battery', 'Hydrogen'], 'Sea': ['Hydrogen', 'Ammonia', 'Methanol']}
FEATS = ['green_Road', 'green_Rail', 'green_Sea', 'tot_Road', 'tot_Rail', 'tot_Sea', 'hfo_Sea', 'n_edge_inv', 'nu_Rail', 'nu_Sea']

def plan_state(p):
    if p.startswith('WS_'): return load(f'Ap_fuel_scenarios_25_ws_{p[3:]}.pkl')['state']
    return load(f'C_plan_{p}.pkl')['state']
def feats(st):
    q = st['q']; f = {}
    for m in GREEN:
        f['green_' + m] = sum(v for (mm, ff), v in q.items() if mm == m and ff in GREEN[m])
        f['tot_' + m] = sum(v for (mm, ff), v in q.items() if mm == m)
    f['hfo_Sea'] = q[('Sea', 'HFO')]; f['n_edge_inv'] = float(sum(st['eps'].values()))
    f['nu_Rail'] = sum(v for k, v in st['nu'].items() if k[1] == 'Rail'); f['nu_Sea'] = sum(v for k, v in st['nu'].items() if k[1] == 'Sea')
    return np.array([f[k] for k in FEATS])

# ---- data
PHI = {p: feats(plan_state(p)) for p in plans}; rows = []; Fp = {}; Qp = {}
for p in plans:
    Fs = []; Qp[p] = {}
    for s in S9:
        try: r = load(f'C_eval_{p}_{s}.pkl')
        except FileNotFoundError: continue
        if r['status'] != 'optimal': continue
        rows.append((p, s, r['F'], r['Q'])); Fs.append(r['F']); Qp[p][s] = r['Q']
    Fp[p] = float(np.mean(Fs)); print('PLAN', p, 'F', round(Fp[p], 3), 'F spread', round(max(Fs) - min(Fs), 4), 'n', len(Fs),
                                    'true objective', round(mean_cvar(Fp[p], [Qp[p][s] for s in S9]), 3) if len(Fs) == 9 else None, flush=True)
X = np.array([np.concatenate([PHI[p], [LEV[s[0]], LEV[s[1]]]]) for p, s, F, Q in rows]); y = np.array([Q for *_, Q in rows])
mu, sd = X.mean(0), X.std(0); sd[sd < 1e-9] = 1.0; ymu, ysd = y.mean(), y.std()
Xs, ys = (X - mu) / sd, (y - ymu) / ysd
def fit(Xa, ya, seed=0):
    best = None
    for sdx in range(seed, seed + 5):
        net = MLPRegressor(hidden_layer_sizes=(HID,), activation='relu', solver='lbfgs', alpha=L2, max_iter=20000, tol=1e-9, random_state=sdx).fit(Xa, ya)
        if best is None or net.loss_ < best.loss_: best = net
    return best
net = fit(Xs, ys); pred = net.predict(Xs) * ysd + ymu
print('FIT samples', len(y), 'features', X.shape[1], 'hidden', HID, 'train RMSE', round(float(np.sqrt(np.mean((pred - y) ** 2))), 3), 'max abs err', round(float(np.abs(pred - y).max()), 3), 'Q range', round(y.min(), 1), round(y.max(), 1), flush=True)
# leave-one-plan-out
errs = []
for p in plans:
    tr = np.array([r[0] != p for r in rows]); n2 = fit(Xs[tr], ys[tr]); e = n2.predict(Xs[~tr]) * ysd + ymu - y[~tr]; errs.append(e)
    print('  LOPO', p, 'RMSE', round(float(np.sqrt(np.mean(e ** 2))), 3), flush=True)
errs = np.concatenate(errs); print('LOPO overall RMSE', round(float(np.sqrt(np.mean(errs ** 2))), 3), 'max', round(float(np.abs(errs).max()), 3), flush=True)

# ---- embed
bd = make_data('fuel_scenarios', pess_first=True); s0 = 'BB'; set_scen(bd, [s0]); mi = solve_init(bd); m = build(bd, mi); M = m.model
tl = bd.T_TIME_FIRST_STAGE[-1]
qv = lambda mm, ff: M.q_transp_amount[(mm, ff, tl, s0)]
fe = {}
for mm in GREEN:
    fe['green_' + mm] = sum(qv(mm, ff) for ff in GREEN[mm]); fe['tot_' + mm] = sum(qv(mm, ff) for ff in bd.FM_FUEL[mm])
fe['hfo_Sea'] = qv('Sea', 'HFO')
fe['n_edge_inv'] = sum(M.epsilon_edge[k] for k in bd.ET_INV_S if k[-2] in bd.T_TIME_FIRST_STAGE)
fe['nu_Rail'] = sum(M.nu_node[k] for k in bd.NM_CAP_INCR_T_S if k[-2] in bd.T_TIME_FIRST_STAGE and k[1] == 'Rail')
fe['nu_Sea'] = sum(M.nu_node[k] for k in bd.NM_CAP_INCR_T_S if k[-2] in bd.T_TIME_FIRST_STAGE and k[1] == 'Sea')
K = len(FEATS); PL = list(plans); PHIm = np.array([PHI[p] for p in PL]); lo, hi = PHIm.min(0), PHIm.max(0)
M.sur_lam = pyo.Var(range(len(PL)), bounds=(0, 1))
M.sur_hull_sum = pyo.Constraint(expr=sum(M.sur_lam[i] for i in range(len(PL))) == 1)
M.sur_phi = pyo.Var(range(K))            # standardised features
M.sur_hull = pyo.ConstraintList(); M.sur_link = pyo.ConstraintList()
for k in range(K):
    M.sur_link.add(M.sur_phi[k] * float(sd[k]) + float(mu[k]) == fe[FEATS[k]])
    M.sur_hull.add(M.sur_phi[k] == sum(M.sur_lam[i] * float((PHIm[i, k] - mu[k]) / sd[k]) for i in range(len(PL))))
W1, b1, W2, b2 = net.coefs_[0], net.intercepts_[0], net.coefs_[1][:, 0], float(net.intercepts_[1][0])
los, his = (lo - mu[:K]) / sd[:K], (hi - mu[:K]) / sd[:K]
SJ = [(s, j) for s in S9 for j in range(HID)]
M.sur_h = pyo.Var(SJ, within=pyo.NonNegativeReals); M.sur_d = pyo.Var(SJ, within=pyo.Binary); M.sur_relu = pyo.ConstraintList(); nbin = 0
for s in S9:
    xi = (np.array([LEV[s[0]], LEV[s[1]]]) - mu[K:]) / sd[K:]
    for j in range(HID):
        c = float(W1[K:, j] @ xi + b1[j]); w = W1[:K, j]
        pre = sum(float(w[k]) * M.sur_phi[k] for k in range(K)) + c
        Lb = float(c + np.sum(np.where(w > 0, w * los, w * his))); Ub = float(c + np.sum(np.where(w > 0, w * his, w * los)))
        if Ub <= 0: M.sur_h[s, j].fix(0); M.sur_d[s, j].fix(0)
        elif Lb >= 0: M.sur_relu.add(M.sur_h[s, j] == pre); M.sur_d[s, j].fix(1)
        else:
            nbin += 1
            M.sur_relu.add(M.sur_h[s, j] >= pre); M.sur_relu.add(M.sur_h[s, j] <= pre - Lb * (1 - M.sur_d[s, j])); M.sur_relu.add(M.sur_h[s, j] <= Ub * M.sur_d[s, j])
M.sur_Q = pyo.Expression(S9, rule=lambda M, s: ymu + ysd * (sum(float(W2[j]) * M.sur_h[s, j] for j in range(HID)) + b2))
M.sur_u = pyo.Var(within=pyo.Reals); M.sur_z = pyo.Var(S9, within=pyo.NonNegativeReals)
M.sur_cvar = pyo.Constraint(S9, rule=lambda M, s: M.sur_z[s] >= M.sur_Q[s] - M.sur_u)
M.objective_function.deactivate()
M.sur_obj = pyo.Objective(expr=M.FirstStageCosts[s0] + LAM * M.sur_u + (1 - LAM) * sum(M.sur_Q[s] for s in S9) / 9 + LAM / (1 - ALPHA) * sum(M.sur_z[s] for s in S9) / 9, sense=pyo.minimize)
print('EMBED relu units', len(SJ), 'binaries needed', nbin, 'hull points', len(PL), flush=True)
t = time.time(); m.solve_model(TimeLimit=1500); ts = time.time() - t
F = sum(pyo.value(M.StageCosts[tt, s0]) for tt in bd.T_TIME_FIRST_STAGE); Qh = {s: pyo.value(M.sur_Q[s]) for s in S9}
st = get_state(m, bd, s0); lam = [pyo.value(M.sur_lam[i]) for i in range(len(PL))]
print('SOLVED', round(ts, 1), 's predicted objective', round(pyo.value(M.sur_obj), 3), 'F', round(F, 3), 'predicted mean-CVaR check', round(mean_cvar(F, list(Qh.values())), 3))
print('hull weights', {PL[i]: round(l, 3) for i, l in enumerate(lam) if l > 1e-4}); print('features', dict(zip(FEATS, np.round(feats(st), 3))))
save({'name': out_name, 'state': st, 'F_pred': F, 'Q_pred': Qh, 'obj_pred': pyo.value(M.sur_obj), 'solve_s': ts, 'nbin': nbin, 'plans': PL, 'lam': lam,
      'train_rmse': float(np.sqrt(np.mean((pred - y) ** 2))), 'lopo_rmse': float(np.sqrt(np.mean(errs ** 2))), 'Fp': Fp, 'Qp': Qp}, f'C_plan_{out_name}.pkl')
print('DONE')
