"""Disruption test: scenario-dependent loss of rail capacity in the 2034 period, rerouting as recourse.
usage: python testB.py ws|eval|sp
"""
import sys, time, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stramlib import *
phase = sys.argv[1]
DOVRE = ('Hamar', 'Trondheim', 'Rail', 1.0); SOR1 = ('Skien', 'Kristiansand', 'Rail', 1.0); SOR2 = ('Kristiansand', 'Stavanger', 'Rail', 1.0); OFOT = ('Narvik', 'Umeå', 'Rail', 1.0)
DISR = {'N0': {}, 'D1': {DOVRE: 0.0}, 'D2': {SOR1: 0.0, SOR2: 0.0}, 'D3': {OFOT: 0.5}, 'D4': {}, 'D5': 'ALLRAIL'}
NODE_DISR = {'D4': {('Oslo', 'Sea'): 0.5, ('Bergen', 'Sea'): 0.5, ('Stavanger', 'Sea'): 0.5}}
TD = 2034
bd = make_data('disruption_scenarios'); ALL = list(bd.S_SCENARIOS_ALL)
if len(sys.argv) > 2: ALL = sys.argv[2].split(',')
DISR['D5'] = {e: 0.5 for e in bd.E_EDGES_INV}
bd.AVAIL_EDGE = {(e, TD, s): v for s, d in DISR.items() for e, v in d.items()}
bd.AVAIL_NODE = {(i, mm, TD, s): v for s, d in NODE_DISR.items() for (i, mm), v in d.items()}
bd.INERTIA_OFF = set()

def summary(m, s):
    M = m.model
    q = {mm: {t: sum(pyo.value(M.q_transp_amount[mm, f, t, s]) for f in bd.FM_FUEL[mm]) for t in bd.T_TIME_PERIODS} for mm in bd.M_MODES}
    em = {t: pyo.value(M.total_emissions[t, s]) for t in bd.T_TIME_PERIODS}
    st = {t: pyo.value(M.StageCosts[t, s]) for t in bd.T_TIME_PERIODS}
    return {'q_mode': q, 'emissions': em, 'stage': st, 'served_min': min(served_share(m, bd, s).values())}

def run_single(s, plan=None, inertia_off=False):
    bd.INERTIA_OFF = {('Rail', TD, s)} if inertia_off else set()
    set_scen(bd, [s]); mi = solve_init(bd); m = build(bd, mi)
    if plan is not None: apply_state(m, bd, s, plan)
    try:
        m.solve_model(TimeLimit=900)
    except Exception as ex:
        return {'scenario': s, 'status': 'infeasible/failed: ' + str(ex)[:120], 'inertia_off': inertia_off}
    F, Q = stage_costs(m, bd, s)
    rec = {'scenario': s, 'status': 'optimal', 'inertia_off': inertia_off, 'obj': pyo.value(m.model.objective_function), 'F': F, 'Q': Q,
           'solve_s': m.last_solve_time, 'state': get_state(m, bd, s)}
    rec.update(summary(m, s)); return rec

if phase in ('ws', 'eval'):
    plan = load('B_ws_N0.pkl')['state'] if phase == 'eval' else None
    for s in ALL:
        rec = run_single(s, plan)
        if rec['status'] != 'optimal':
            print('RESULT', phase, s, 'inertia on:', rec['status'], flush=True)
            save(rec, f'B_{phase}_{s}_inertia_on.pkl'); rec = run_single(s, plan, inertia_off=True)
        save(rec, f'B_{phase}_{s}.pkl')
        if rec['status'] == 'optimal':
            print('RESULT', phase, s, 'inertia_off' if rec['inertia_off'] else 'inertia_on', round(rec['obj'], 3), 'F', round(rec['F'], 3), 'Q', round(rec['Q'], 3),
                  'rail tkm', {t: round(v) for t, v in rec['q_mode']['Rail'].items()}, 'stage2034', round(rec['stage'][2034], 2), 'served', round(rec['served_min'], 5), 'solve', round(rec['solve_s'], 1), flush=True)
        else: print('RESULT', phase, s, 'inertia off:', rec['status'], flush=True)
elif phase == 'sp':
    off = {s for s in ALL if load(f'B_ws_{s}.pkl').get('inertia_off')}
    bd.INERTIA_OFF = {('Rail', TD, s) for s in off}
    t = time.time(); set_scen(bd, ALL); mi = solve_init(bd); m = build(bd, mi); print('SP built', round(time.time() - t, 1), 's peakMB', round(peak_mb()), flush=True)
    m.solve_model(TimeLimit=2400)
    rec = {'obj': pyo.value(m.model.objective_function), 'solve_s': m.last_solve_time, 'peak_mb': peak_mb(), 'state': get_state(m, bd, ALL[0]), 'per': {}}
    for s in ALL:
        F, Q = stage_costs(m, bd, s); rec['per'][s] = dict(F=F, Q=Q, **summary(m, s))
        print('SP', s, 'F', round(F, 3), 'Q', round(Q, 3), flush=True)
    save(rec, 'B_sp.pkl'); print('SP_OBJ', rec['obj'], 'solve', round(rec['solve_s'], 1), 'peakMB', round(rec['peak_mb']), flush=True)
print('DONE', phase)
