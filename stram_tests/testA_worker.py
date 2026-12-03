"""Scenario-wise solves for a large scenario tree.
usage: python testA_worker.py <sheet> ws|eval <worker_index> <n_workers> [plan_scenario]
"""
import sys, time, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stramlib import *
sheet, mode, wi, nw = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
plan_s = sys.argv[5] if len(sys.argv) > 5 else None
PESS = bool(int(os.environ.get('PESS', '0'))); TAG = 'Ap' if PESS else 'A'
t0 = time.time(); bd = make_data(sheet, pess_first=PESS); ALL = list(bd.S_SCENARIOS_ALL)
print('DATA', sheet, len(ALL), 'scenarios', round(time.time() - t0, 1), 's', 'peakMB', round(peak_mb()), flush=True)
plan = load(f'{TAG}_{sheet}_ws_{plan_s}.pkl')['state'] if mode == 'eval' else None
for k, s in enumerate(ALL):
    if k % nw != wi: continue
    t = time.time(); set_scen(bd, [s]); mi = solve_init(bd); m = build(bd, mi)
    if plan is not None: apply_state(m, bd, s, plan)
    tb = time.time() - t; m.solve_model(); F, Q = stage_costs(m, bd, s)
    rec = {'scenario': s, 'obj': pyo.value(m.model.objective_function), 'F': F, 'Q': Q, 'build_s': tb,
           'solve_s': m.last_solve_time, 'peak_mb': peak_mb(), 'served_min': min(served_share(m, bd, s).values())}
    if mode == 'ws': rec['state'] = get_state(m, bd, s)
    save(rec, f'{TAG}_{sheet}_{mode}{"_"+plan_s if plan_s else ""}_{s}.pkl')
    print('RESULT', mode, s, round(rec['obj'], 4), round(F, 3), round(Q, 3), 'build', round(tb, 1), 'solve', round(rec['solve_s'], 1), 'peakMB', round(rec['peak_mb']), flush=True)
    del m, mi
print('DONE', mode, wi, round(time.time() - t0, 1), 's')
