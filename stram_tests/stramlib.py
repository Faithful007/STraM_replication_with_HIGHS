"""Helpers for the three feasibility tests. Run with the STraM folder as working directory."""
import os, sys, time, pickle
sys.path.insert(0, os.getcwd())
import numpy as np
from Model import TranspModel, RiskInformation
from Data.ConstructData import TransportSets
from Data.interpolate import interpolate
import pyomo.environ as pyo

TP = [2023, 2028, 2034, 2040, 2050]
LAM, ALPHA = 0.3, 0.8

def make_data(sheet='fuel_scenarios', co2_fee='base', pess_first=False, pess_name='PP'):
    """pess_first=True gives every scenario the first-stage transport costs of the pessimistic scenario.
    STraM forces first-stage stage costs to be equal across scenarios, so in the extensive form they equal
    the largest scenario value, which is the pessimistic scenario's. With this switch a single-scenario
    model has exactly the cost the extensive form assigns: F_PP(x) + Q_s(x)."""
    bd = TransportSets(sheet_name_scenarios=sheet, co2_fee=co2_fee)
    bd = interpolate(bd, TP, 2)
    bd.risk_information = RiskInformation(LAM, ALPHA)
    if pess_first:
        first = set(bd.T_TIME_FIRST_STAGE); viol = 0; n = 0
        for key in list(bd.C_TRANSP_COST):
            if len(key) == 8 and key[6] in first:
                ref = bd.C_TRANSP_COST[key[:7] + (pess_name,)]; n += 1
                if bd.C_TRANSP_COST[key] > ref + 1e-9: viol += 1
                bd.C_TRANSP_COST[key] = ref
        print('PESS_FIRST: first-stage cost entries', n, 'entries above the pessimistic scenario', viol, flush=True)
    return bd

def set_scen(bd, scens):
    bd.S_SCENARIOS = list(scens); bd.combined_sets()

def solve_init(bd):
    T = bd.T_TIME_PERIODS; bd.T_TIME_PERIODS = [T[0]]; bd.combined_sets()
    mi = TranspModel(data=bd, risk_info=bd.risk_information)
    mi.emission_cap_constraint = False; mi.construct_model(); mi.solve_model()
    bd.T_TIME_PERIODS = T; bd.combined_sets()
    return mi

def build(bd, mi, hook=None):
    m = TranspModel(data=bd, risk_info=bd.risk_information)
    m.NoBalancingTrips = None; m.single_time_period = None; m.emission_cap_constraint = False
    if hook is not None: hook(m, 'pre')
    m.construct_model(); m.fix_first_time_period(mi)
    if hook is not None: hook(m, 'post')
    return m

def get_state(m, bd, s):
    """Linking state between the stages: first-stage investments and the 2028 fleet mix."""
    M = m.model; tl = bd.T_TIME_FIRST_STAGE[-1]; st = {'eps': {}, 'ups': {}, 'nu': {}, 'q': {}}
    for k in bd.ET_INV_S:
        if k[-1] == s and k[-2] in bd.T_TIME_FIRST_STAGE: st['eps'][k[:-1]] = round(M.epsilon_edge[k].value or 0)
    for (e, f, t, ss) in bd.UT_UPG_S:
        if ss == s and t in bd.T_TIME_FIRST_STAGE: st['ups'][(e, f, t)] = round(M.upsilon_upg[(e, f, t, ss)].value or 0)
    for k in bd.NM_CAP_INCR_T_S:
        if k[-1] == s and k[-2] in bd.T_TIME_FIRST_STAGE: st['nu'][k[:-1]] = max(0.0, M.nu_node[k].value or 0.0)
    for (mm, f, t, ss) in bd.MFT_S:
        if ss == s and t == tl: st['q'][(mm, f)] = max(0.0, M.q_transp_amount[(mm, f, t, ss)].value or 0.0)
    return st

def apply_state(m, bd, s, st, rel=1e-5, ab=1e-6):
    M = m.model; tl = bd.T_TIME_FIRST_STAGE[-1]
    for k, v in st['eps'].items(): M.epsilon_edge[k + (s,)].fix(v)
    for (e, f, t), v in st['ups'].items(): M.upsilon_upg[(e, f, t, s)].fix(v)
    for k, v in st['nu'].items(): M.nu_node[k + (s,)].fix(v)
    for (mm, f), v in st['q'].items():
        var = M.q_transp_amount[(mm, f, tl, s)]
        var.setlb(max(0.0, v - rel * abs(v) - ab)); var.setub(v + rel * abs(v) + ab)

def stage_costs(m, bd, s):
    M = m.model
    F = sum(pyo.value(M.StageCosts[t, s]) for t in bd.T_TIME_PERIODS if t in bd.T_TIME_FIRST_STAGE)
    Q = sum(pyo.value(M.StageCosts[t, s]) for t in bd.T_TIME_PERIODS if t in bd.T_TIME_SECOND_STAGE)
    return F, Q

def mean_cvar(F, Qs, lam=LAM, alpha=ALPHA):
    """STraM objective for first-stage cost F and equally likely second-stage costs Qs."""
    q = np.asarray(Qs, float)
    best = min(lam * u + (1 - lam) * q.mean() + lam / (1 - alpha) * np.maximum(q - u, 0).mean() for u in q)
    return float(F + best)

def served_share(m, bd, s):
    out = {}
    for t in bd.T_TIME_PERIODS:
        dem = sum(v for (o, d, p, tt), v in bd.D_DEMAND.items() if tt == t and v >= 0.001)
        sv = sum(pyo.value(m.model.h_path[k, p, t, s]) for k in bd.K_PATHS for p in bd.P_PRODUCTS)
        out[t] = sv / dem
    return out

def peak_mb():
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    except ImportError:          # Windows
        try:
            import psutil; return psutil.Process().memory_info().peak_wset / 1024.0 ** 2
        except Exception: return float('nan')

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out')
os.makedirs(OUT, exist_ok=True)

def save(obj, name):
    with open(os.path.join(OUT, name), 'wb') as f: pickle.dump(obj, f)

def load(name):
    with open(os.path.join(OUT, name), 'rb') as f: return pickle.load(f)
