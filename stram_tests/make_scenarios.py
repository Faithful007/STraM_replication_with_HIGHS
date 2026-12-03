"""Add 16- and 25-scenario trees to STraM's Data/scenarios.xlsx.

Run once from the STraM folder:  python make_scenarios.py
New cost levels are interpolated between the existing O (optimistic), B (base) and P (pessimistic):
  25 scenarios: O, Q (halfway O-B), B, R (halfway B-P), P       -> sheet fuel_scenarios_25
  16 scenarios: O, X (1/3 from O to P), Y (2/3 from O to P), P  -> sheet fuel_scenarios_16
The sheet disruption_scenarios (six scenarios with base fuel costs) is added for the disruption test.
A backup of the original file is written next to it.
"""
import shutil, itertools, os
import pandas as pd, openpyxl

path = os.path.join('Data', 'scenarios.xlsx')
if not os.path.exists(path + '.orig'): shutil.copy(path, path + '.orig')
cf = pd.read_excel(path, sheet_name='cost_factor').dropna(how='all')
cf = cf[cf['Scenario'].isin(['O', 'B', 'P'])]
key = ['Time Period', 'Mode', 'Product Group', 'Fuel']
w = cf.pivot_table(index=key, columns='Scenario', values='Cost Factor').reset_index()
new = {'Q': 0.5 * w['O'] + 0.5 * w['B'], 'R': 0.5 * w['B'] + 0.5 * w['P'],
       'X': w['O'] + (w['P'] - w['O']) / 3.0, 'Y': w['O'] + 2.0 * (w['P'] - w['O']) / 3.0}
wb = openpyxl.load_workbook(path)
ws = wb['cost_factor']
existing = {ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)}
row = 1 + len(cf) + 1
if not (set(new) & existing):
    for lev, vals in new.items():
        for i in range(len(w)):
            rec = [lev, int(w.loc[i, 'Time Period']), w.loc[i, 'Mode'], w.loc[i, 'Product Group'], w.loc[i, 'Fuel'], float(vals[i])]
            for c, v in enumerate(rec, start=1): ws.cell(row=row, column=c, value=v)
            row += 1
for name, levels in [('fuel_scenarios_25', ['O', 'Q', 'B', 'R', 'P']), ('fuel_scenarios_16', ['O', 'X', 'Y', 'P'])]:
    if name in wb.sheetnames: del wb[name]
    sh = wb.create_sheet(name)
    sh.append(['Scenario', 'Name', 'Probability', 'Fossil', 'Electricity'])
    for i, (f, e) in enumerate(itertools.product(levels, levels)):
        sh.append([i, f + e, 1.0 / len(levels) ** 2, f, e])
if 'disruption_scenarios' in wb.sheetnames: del wb['disruption_scenarios']
sh = wb.create_sheet('disruption_scenarios')
sh.append(['Scenario', 'Name', 'Probability', 'Fossil', 'Electricity'])
for i, n in enumerate(['N0', 'D1', 'D2', 'D3', 'D4', 'D5']): sh.append([i, n, 1.0 / 6, 'B', 'B'])   # base fuel costs in all
wb.save(path)
print('written', path, 'levels added:', sorted(new))
