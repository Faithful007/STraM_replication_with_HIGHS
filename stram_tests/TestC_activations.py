"""Test C with four activation functions: train, embed in STraM, solve, evaluate, compare.

usage (from the STraM folder, after Test C steps 1 and 2):
    python ./stram_tests/testC_activations.py plan1 plan2 ...

The four embedded activations are all piecewise linear, so the embedded model stays a
mixed-integer linear programme that HiGHS can solve:
    relu      max(z, 0)                    1 binary per unit
    leaky     max(z, 0.1 z)                1 binary per unit
    hardtanh  z clipped to [-1, 1]         2 binaries per unit
    maxout    max over K affine pieces     no binaries (convex; exact because the model minimises)
tanh is also trained, for the prediction comparison only. It is smooth, so it cannot be
written as linear constraints and is not embedded.

Results already in stram_tests/out/ are reused; set REDO=1 to recompute them.
Settings: HID (default 8) hidden units or maxout pieces, L2 (default 0.01) weight decay.
"""
import sys, os, time
import numpy as np
from scipy.optimize import minimize

HID = int(os.environ.get('HID', '8')); L2 = float(os.environ.get('L2', '0.01')); LEAK = 0.1
EMBED = ['relu', 'leaky', 'hardtanh', 'maxout']; FIT_ONLY = ['tanh']
S9 = ['OO', 'OB', 'OP', 'BO', 'BB', 'BP', 'PO', 'PB', 'PP']; LEV = {'O': -1.0, 'B': 0.0, 'P': 1.0}
GREEN = {'Road': ['Battery', 'Hydrogen'], 'Rail': ['Battery', 'Hydrogen'], 'Sea': ['Hydrogen', 'Ammonia', 'Methanol']}
FEATS = ['green_Road', 'green_Rail', 'green_Sea', 'tot_Road', 'tot_Rail', 'tot_Sea', 'hfo_Sea', 'n_edge_inv', 'nu_Rail', 'nu_Sea']

# ---------------------------------------------------------------- networks (numpy)
def act_f(a, z):
    if a == 'relu': return np.maximum(z, 0.0)
    if a == 'leaky': return np.where(z > 0, z, LEAK * z)
    if a == 'hardtanh': return np.clip(z, -1.0, 1.0)
    if a == 'tanh': return np.tanh(z)
    raise ValueError(a)

def act_d(a, z):
    if a == 'relu': return (z > 0).astype(float)
    if a == 'leaky': return np.where(z > 0, 1.0, LEAK)
    if a == 'hardtanh': return (np.abs(z) < 1.0).astype(float)
    if a == 'tanh': return 1.0 - np.tanh(z) ** 2
    raise ValueError(a)

def unpack(a, th, nin, H):
    if a == 'maxout': return {'act': a, 'W': th[:nin * H].reshape(nin, H), 'b': th[nin * H:]}
    i = nin * H
    return {'act': a, 'W1': th[:i].reshape(nin, H), 'b1': th[i:i + H], 'W2': th[i + H:i + 2 * H], 'b2': float(th[i + 2 * H])}

def forward(net, X):
    if net['act'] == 'maxout': return (X @ net['W'] + net['b']).max(1)
    return act_f(net['act'], X @ net['W1'] + net['b1']) @ net['W2'] + net['b2']

def loss_grad(th, a, X, y, H, alpha):
    n, nin = X.shape; net = unpack(a, th, nin, H)
    if a == 'maxout':
        Z = X @ net['W'] + net['b']; j = Z.argmax(1); r = Z[np.arange(n), j] - y
        G = np.zeros((n, H)); G[np.arange(n), j] = r / n
        gW = X.T @ G + alpha * net['W'] / n; gb = G.sum(0)
        return 0.5 * np.mean(r ** 2) + 0.5 * alpha * np.sum(net['W'] ** 2) / n, np.concatenate([gW.ravel(), gb])
    Z = X @ net['W1'] + net['b1']; Hh = act_f(a, Z); r = Hh @ net['W2'] + net['b2'] - y
    gW2 = Hh.T @ r / n + alpha * net['W2'] / n; gb2 = r.mean()
    D = np.outer(r, net['W2']) * act_d(a, Z) / n
    gW1 = X.T @ D + alpha * net['W1'] / n; gb1 = D.sum(0)
    L = 0.5 * np.mean(r ** 2) + 0.5 * alpha * (np.sum(net['W1'] ** 2) + np.sum(net['W2'] ** 2)) / n
    return L, np.concatenate([gW1.ravel(), gb1, gW2, [gb2]])

def fit(a, X, y, H=None, alpha=None, seeds=8):
    """Train on standardised X, y with L-BFGS from several starting points; keep the best."""
    H = HID if H is None else H; alpha = L2 if alpha is None else alpha
    n, nin = X.shape; best = None
    for sd in range(seeds):
        rng = np.random.default_rng(sd)
        if a == 'maxout': th0 = np.concatenate([rng.normal(0, 0.5, nin * H), rng.normal(0, 0.5, H)])
        else:
            lim = np.sqrt(6.0 / (nin + H)); lim2 = np.sqrt(6.0 / (H + 1))
            th0 = np.concatenate([rng.uniform(-lim, lim, nin * H), rng.uniform(-lim, lim, H), rng.uniform(-lim2, lim2, H), [0.0]])
        res = minimize(loss_grad, th0, args=(a, X, y, H, alpha), jac=True, method='L-BFGS-B', options={'maxiter': 20000, 'maxfun': 40000, 'ftol': 1e-12, 'gtol': 1e-9})
        if best is None or res.fun < best.fun: best = res
    return unpack(a, best.x, nin, H)

# ---------------------------------------------------------------- embedding (Pyomo)
def _relu(M, pyo, pre, Lb, Ub):
    """h = max(pre, 0) for pre in [Lb, Ub]. Returns (expression, binaries used)."""
    if Ub <= 0: return 0.0, 0
    if Lb >= 0: return pre, 0
    h = M.sur_h.add(); h.setlb(0.0); h.setub(Ub); d = M.sur_d.add()
    M.sur_con.add(h >= pre); M.sur_con.add(h <= pre - Lb * (1 - d)); M.sur_con.add(h <= Ub * d)
    return h, 1

def _leaky(M, pyo, pre, Lb, Ub):
    """h = max(pre, LEAK * pre) for pre in [Lb, Ub]."""
    if Ub <= 0: return LEAK * pre, 0
    if Lb >= 0: return pre, 0
    h = M.sur_h.add(); h.setlb(LEAK * Lb); h.setub(Ub); d = M.sur_d.add()
    M.sur_con.add(h >= pre); M.sur_con.add(h >= LEAK * pre)
    M.sur_con.add(h <= LEAK * pre + (1 - LEAK) * Ub * d); M.sur_con.add(h <= pre - (1 - LEAK) * Lb * (1 - d))
    return h, 1

def embed(M, pyo, net, K, phi, xi, lo, hi):
    """Write the network into model M. phi[k] are the K standardised plan features (Pyomo variables or
    expressions) with bounds lo, hi; xi maps each scenario to its standardised scenario inputs.
    Returns ({scenario: expression for the standardised output}, number of binaries)."""
    M.sur_h = pyo.VarList(domain=pyo.Reals); M.sur_d = pyo.VarList(domain=pyo.Binary); M.sur_con = pyo.ConstraintList()
    out = {}; nbin = 0; a = net['act']
    W = net['W'] if a == 'maxout' else net['W1']; b = net['b'] if a == 'maxout' else net['b1']
    if a == 'maxout': M.sur_t = pyo.Var(list(xi), domain=pyo.Reals)
    for s, x in xi.items():
        hs = []
        for j in range(W.shape[1]):
            c = float(W[K:, j] @ x + b[j]); w = W[:K, j]
            pre = sum(float(w[k]) * phi[k] for k in range(K)) + c
            Lb = float(c + np.sum(np.where(w > 0, w * lo, w * hi))); Ub = float(c + np.sum(np.where(w > 0, w * hi, w * lo)))
            if a == 'maxout': M.sur_con.add(M.sur_t[s] >= pre); continue
            if a == 'relu': h, nb = _relu(M, pyo, pre, Lb, Ub)
            elif a == 'leaky': h, nb = _leaky(M, pyo, pre, Lb, Ub)
            elif a == 'hardtanh':          # clip(z, -1, 1) = relu(z + 1) - relu(z - 1) - 1
                h1, n1 = _relu(M, pyo, pre + 1.0, Lb + 1.0, Ub + 1.0); h2, n2 = _relu(M, pyo, pre - 1.0, Lb - 1.0, Ub - 1.0)
                h, nb = h1 - h2 - 1.0, n1 + n2
            else: raise ValueError(a + ' cannot be embedded as linear constraints')
            hs.append(h); nbin += nb
        out[s] = M.sur_t[s] if a == 'maxout' else sum(float(net['W2'][j]) * hs[j] for j in range(len(hs))) + net['b2']
    return out, nbin

# ---------------------------------------------------------------- STraM part
def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import stramlib as sl
    pyo = sl.pyo; plans = sys.argv[1:]; redo = os.environ.get('REDO') == '1'
    if not plans: sys.exit('No plan names given. Set PLANS first, then: python ./stram_tests/testC_activations.py $PLANS')
    have = lambda fn: os.path.exists(os.path.join(sl.OUT, fn)) and not redo
    def plan_state(p):
        if p.startswith('WS_'): return sl.load(f'Ap_fuel_scenarios_25_ws_{p[3:]}.pkl')['state']
        return sl.load(f'C_plan_{p}.pkl')['state']
    def feats(st):
        q = st['q']; f = {}
        for m in GREEN:
            f['green_' + m] = sum(v for (mm, ff), v in q.items() if mm == m and ff in GREEN[m])
            f['tot_' + m] = sum(v for (mm, ff), v in q.items() if mm == m)
        f['hfo_Sea'] = q[('Sea', 'HFO')]; f['n_edge_inv'] = float(sum(st['eps'].values()))
        f['nu_Rail'] = sum(v for k, v in st['nu'].items() if k[1] == 'Rail'); f['nu_Sea'] = sum(v for k, v in st['nu'].items() if k[1] == 'Sea')
        return np.array([f[k] for k in FEATS])

    # ---- training data
    PHI = {p: feats(plan_state(p)) for p in plans}; rows = []; best_train = None
    for p in plans:
        Fs = []; Qs = []
        for s in S9:
            r = sl.load(f'C_eval_{p}_{s}.pkl')
            if r['status'] != 'optimal': continue
            rows.append((p, s, r['Q'])); Fs.append(r['F']); Qs.append(r['Q'])
        if len(Qs) == 9:
            o = sl.mean_cvar(float(np.mean(Fs)), Qs)
            if best_train is None or o < best_train[1]: best_train = (p, o)
    X = np.array([np.concatenate([PHI[p], [LEV[s[0]], LEV[s[1]]]]) for p, s, Q in rows]); y = np.array([Q for *_, Q in rows])
    mu, sd = X.mean(0), X.std(0); sd[sd < 1e-9] = 1.0; ymu, ysd = y.mean(), y.std(); Xs, ys = (X - mu) / sd, (y - ymu) / ysd
    K = len(FEATS); PL = list(plans); PHIm = np.array([PHI[p] for p in PL])
    lo, hi = (PHIm.min(0) - mu[:K]) / sd[:K], (PHIm.max(0) - mu[:K]) / sd[:K]
    xi = {s: (np.array([LEV[s[0]], LEV[s[1]]]) - mu[K:]) / sd[K:] for s in S9}
    print('DATA samples', len(y), 'plans', len(PL), 'hidden units or pieces', HID, 'weight decay', L2, flush=True)
    print('BEST TRAINING PLAN', best_train[0], round(best_train[1], 3), flush=True)

    # ---- fit and leave-one-plan-out error
    R = {}
    for a in EMBED + FIT_ONLY:
        t = time.time(); net = fit(a, Xs, ys); e = forward(net, Xs) * ysd + ymu - y; errs = []
        for p in PL:
            tr = np.array([r[0] != p for r in rows]); n2 = fit(a, Xs[tr], ys[tr], seeds=4); errs.append(forward(n2, Xs[~tr]) * ysd + ymu - y[~tr])
        errs = np.concatenate(errs)
        R[a] = {'net': net, 'train_rmse': float(np.sqrt(np.mean(e ** 2))), 'lopo_rmse': float(np.sqrt(np.mean(errs ** 2))), 'lopo_max': float(np.abs(errs).max())}
        print('FIT', a, 'train RMSE', round(R[a]['train_rmse'], 3), 'left-out-plan RMSE', round(R[a]['lopo_rmse'], 3), 'max', round(R[a]['lopo_max'], 3), 'time', round(time.time() - t, 1), 's', flush=True)

    # ---- embed and solve
    bd = sl.make_data('fuel_scenarios', pess_first=True); s0 = 'BB'; sl.set_scen(bd, [s0]); mi = sl.solve_init(bd); tl = bd.T_TIME_FIRST_STAGE[-1]
    for a in EMBED:
        name = 'ACT_' + a
        if have(f'C_plan_{name}.pkl'): R[a].update(sl.load(f'C_plan_{name}.pkl')['info']); print('EMBED', a, 'reused', flush=True); continue
        m = sl.build(bd, mi); M = m.model; net = R[a]['net']
        qv = lambda mm, ff: M.q_transp_amount[(mm, ff, tl, s0)]
        fe = {}
        for mm in GREEN:
            fe['green_' + mm] = sum(qv(mm, ff) for ff in GREEN[mm]); fe['tot_' + mm] = sum(qv(mm, ff) for ff in bd.FM_FUEL[mm])
        fe['hfo_Sea'] = qv('Sea', 'HFO')
        fe['n_edge_inv'] = sum(M.epsilon_edge[k] for k in bd.ET_INV_S if k[-2] in bd.T_TIME_FIRST_STAGE)
        fe['nu_Rail'] = sum(M.nu_node[k] for k in bd.NM_CAP_INCR_T_S if k[-2] in bd.T_TIME_FIRST_STAGE and k[1] == 'Rail')
        fe['nu_Sea'] = sum(M.nu_node[k] for k in bd.NM_CAP_INCR_T_S if k[-2] in bd.T_TIME_FIRST_STAGE and k[1] == 'Sea')
        M.sur_lam = pyo.Var(range(len(PL)), bounds=(0, 1)); M.sur_hull_sum = pyo.Constraint(expr=sum(M.sur_lam[i] for i in range(len(PL))) == 1)
        M.sur_phi = pyo.Var(range(K)); M.sur_hull = pyo.ConstraintList(); M.sur_link = pyo.ConstraintList()
        for k in range(K):
            M.sur_link.add(M.sur_phi[k] * float(sd[k]) + float(mu[k]) == fe[FEATS[k]])
            M.sur_hull.add(M.sur_phi[k] == sum(M.sur_lam[i] * float((PHIm[i, k] - mu[k]) / sd[k]) for i in range(len(PL))))
        out, nbin = embed(M, pyo, net, K, M.sur_phi, xi, lo, hi)
        Qe = {s: ymu + ysd * out[s] for s in S9}
        M.sur_u = pyo.Var(within=pyo.Reals); M.sur_z = pyo.Var(S9, within=pyo.NonNegativeReals)
        M.sur_cvar = pyo.Constraint(S9, rule=lambda M, s: M.sur_z[s] >= Qe[s] - M.sur_u)
        M.objective_function.deactivate()
        M.sur_obj = pyo.Objective(expr=M.FirstStageCosts[s0] + sl.LAM * M.sur_u + (1 - sl.LAM) * sum(Qe[s] for s in S9) / 9 + sl.LAM / (1 - sl.ALPHA) * sum(M.sur_z[s] for s in S9) / 9, sense=pyo.minimize)
        print('EMBED', a, 'binaries', nbin, flush=True)
        t = time.time(); m.solve_model(TimeLimit=1500); ts = time.time() - t
        F = sum(pyo.value(M.StageCosts[tt, s0]) for tt in bd.T_TIME_FIRST_STAGE); st = sl.get_state(m, bd, s0)
        phis = np.array([pyo.value(M.sur_phi[k]) for k in range(K)])
        Qnet = {s: float(forward(net, np.concatenate([phis, xi[s]])[None, :])[0] * ysd + ymu) for s in S9}     # network evaluated outside the model
        chk = max(abs(pyo.value(Qe[s]) - Qnet[s]) for s in S9)
        info = {'nbin': nbin, 'solve_s': ts, 'F_pred': F, 'obj_pred': sl.mean_cvar(F, list(Qnet.values())), 'obj_model': pyo.value(M.sur_obj), 'embed_check': chk,
                'n_edge_inv': float(sum(st['eps'].values())), 'hull': {PL[i]: round(pyo.value(M.sur_lam[i]), 3) for i in range(len(PL)) if pyo.value(M.sur_lam[i]) > 1e-4}}
        sl.save({'name': name, 'state': st, 'info': info}, f'C_plan_{name}.pkl'); R[a].update(info)
        print('SOLVED', a, round(ts, 1), 's predicted objective', round(info['obj_pred'], 3), 'model objective', round(info['obj_model'], 3),
              'embedding check (should be near 0)', round(chk, 5), 'hull weights', info['hull'], flush=True)
        del m

    # ---- true cost of each chosen plan in the nine scenarios
    P = {a: sl.load(f'C_plan_ACT_{a}.pkl')['state'] for a in EMBED}
    for s in S9:
        if all(have(f'C_eval_ACT_{a}_{s}.pkl') for a in EMBED): continue
        sl.set_scen(bd, [s]); mi = sl.solve_init(bd)
        for a in EMBED:
            fn = f'C_eval_ACT_{a}_{s}.pkl'
            if have(fn): continue
            m = sl.build(bd, mi); sl.apply_state(m, bd, s, P[a])
            try: m.solve_model(TimeLimit=600)
            except Exception as ex: print('EVAL', a, s, 'failed', str(ex)[:100], flush=True); sl.save({'status': 'failed'}, fn); continue
            F, Q = sl.stage_costs(m, bd, s); sl.save({'status': 'optimal', 'F': F, 'Q': Q}, fn)
            print('EVAL', a, s, 'F', round(F, 3), 'Q', round(Q, 3), flush=True); del m
    for a in EMBED:
        ev = [sl.load(f'C_eval_ACT_{a}_{s}.pkl') for s in S9]
        R[a]['obj_true'] = sl.mean_cvar(float(np.mean([e['F'] for e in ev])), [e['Q'] for e in ev]) if all(e['status'] == 'optimal' for e in ev) else float('nan')

    # ---- summary
    L = ['', 'SUMMARY  (best training plan: %s, true objective %.3f)' % best_train,
         '%-9s %10s %12s %9s %8s %11s %11s %9s %14s %6s' % ('act', 'train RMSE', 'left-out RMSE', 'binaries', 'solve s', 'predicted', 'true', 'error', 'vs best train', 'rail')]
    for a in EMBED:
        r = R[a]
        L.append('%-9s %10.3f %12.3f %9d %8.1f %11.3f %11.3f %9.3f %14.3f %6.0f' % (a, r['train_rmse'], r['lopo_rmse'], r['nbin'], r['solve_s'], r['obj_pred'], r['obj_true'],
                                                                                 r['obj_pred'] - r['obj_true'], r['obj_true'] - best_train[1], r['n_edge_inv']))
    for a in FIT_ONLY: L.append('%-9s %10.3f %12.3f %9s' % (a, R[a]['train_rmse'], R[a]['lopo_rmse'], 'not embedded'))
    L += ['', 'error = predicted minus true (negative: the surrogate was too optimistic about its own plan)',
          'vs best train = true objective minus the best training plan (positive: worse than a plan already known)']
    print('\n'.join(L))
    with open(os.path.join(sl.OUT, 'C_activations_summary.txt'), 'w') as f: f.write('\n'.join(L) + '\n')
    print('DONE')

if __name__ == '__main__': main()