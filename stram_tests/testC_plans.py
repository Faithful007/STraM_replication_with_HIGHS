"""Test C step 1: generate first-stage plans that differ from the optimum, all solved under scenario BB."""
import sys, time, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stramlib import *
bd = make_data('fuel_scenarios'); s = 'BB'
# base = load('state_BB.pkl')
set_scen(bd, [s]); mi = solve_init(bd)
m0 = build(bd, mi); m0.solve_model(); E28 = pyo.value(m0.model.total_emissions[2028, s]); print('BASE', pyo.value(m0.model.objective_function), 'E2028', E28, flush=True)
def variant(name):
    m = build(bd, mi); M = m.model
    if name == 'NOINV':
        for k in bd.ET_INV_S: M.epsilon_edge[k].fix(0)
    elif name == 'ALLINV':
        for k in bd.ET_INV_S:
            if k[-2] == 2023: M.epsilon_edge[k].fix(1)
    elif name.startswith('E'):
        f = int(name[1:]) / 100.0
        if f < 1: M.total_emissions[2028, s].setub(f * E28)
        else: M.total_emissions[2028, s].setlb(f * E28)
    elif name == 'NOTERM':
        for k in bd.NM_CAP_INCR_T_S:
            if k[-2] in bd.T_TIME_FIRST_STAGE: M.nu_node[k].fix(0)
    try: m.solve_model(TimeLimit=600)
    except Exception as ex: print('PLAN', name, 'failed', str(ex)[:100], flush=True); return
    F, Q = stage_costs(m, bd, s); st = get_state(m, bd, s)
    save({'name': name, 'state': st, 'F': F, 'Q': Q, 'obj': pyo.value(M.objective_function)}, f'C_plan_{name}.pkl')
    print('PLAN', name, round(pyo.value(M.objective_function), 3), 'F', round(F, 3), 'Q', round(Q, 3), 'eps', sum(st['eps'].values()), 'nu', round(sum(st['nu'].values()), 2), flush=True)
for name in sys.argv[1:]: variant(name)
print('DONE')
