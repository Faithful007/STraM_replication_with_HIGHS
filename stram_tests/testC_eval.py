"""Test C step 2: second-stage cost of every plan under every scenario.
usage: python testC_eval.py <worker> <n_workers> plan1 plan2 ...   (plans are names of out/C_plan_*.pkl)
"""
import sys, time, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stramlib import *
wi, nw, plans = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
bd = make_data('fuel_scenarios', pess_first=True); ALL = list(bd.S_SCENARIOS_ALL)
def plan_state(p):
    if p.startswith('WS_'): return load(f'Ap_fuel_scenarios_25_ws_{p[3:]}.pkl')['state']
    return load(f'C_plan_{p}.pkl')['state']
P = {p: plan_state(p) for p in plans}
for k, s in enumerate(ALL):
    if k % nw != wi: continue
    set_scen(bd, [s]); mi = solve_init(bd)
    for p, st in P.items():
        fn = f'C_eval_{p}_{s}.pkl'
        if os.path.exists(os.path.join(OUT, fn)): continue
        m = build(bd, mi); apply_state(m, bd, s, st)
        try: m.solve_model(TimeLimit=600)
        except Exception as ex: print('EVAL', p, s, 'failed', str(ex)[:100], flush=True); save({'plan': p, 'scenario': s, 'status': 'failed'}, fn); continue
        F, Q = stage_costs(m, bd, s)
        save({'plan': p, 'scenario': s, 'status': 'optimal', 'F': F, 'Q': Q, 'solve_s': m.last_solve_time}, fn)
        print('EVAL', p, s, 'F', round(F, 3), 'Q', round(Q, 3), 'solve', round(m.last_solve_time, 1), flush=True)
        del m
print('DONE', wi)
