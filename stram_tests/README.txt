STraM feasibility tests (15 November 2026)
==========================================

These scripts run the three proof-of-concept tests described in Section 9 of
the report (stram_highs_report.pdf):

  Test A  25 scenarios by scenario decomposition
  Test B  disruption scenarios with rerouting as recourse
  Test C  a ReLU-network surrogate of the second-stage cost, embedded in STraM

They were written and run on a Linux machine with Python 3.13, Pyomo 6.10.1
and HiGHS 1.16.0. They have NOT yet been run on the Windows workstation.


SETUP (once)
------------
1. Copy this folder next to your STraM folder, for example C:\STraM\stram_tests.

2. Back up your current Model.py, then replace it with Model_with_tests.py:

     cd /c/STraM/STraM
     cp Model.py Model_backup_before_tests.py
     cp ../stram_tests/Model_with_tests.py Model.py

   Differences from the Model.py you are using now:
     - solve_model() always uses feasibility tolerance 1e-6 (both HiGHS
       settings), whatever value Main.py passes in.
     - The solver log is hidden unless you set STRAM_TEE=1.
     - Rail edge and terminal capacity accept an availability factor
       (data.AVAIL_EDGE, data.AVAIL_NODE). Without it nothing changes.
   Main.py still works with this file.

3. Install one extra package (Test C only):

     python -m pip install scikit-learn

4. Add the new scenario trees to Data/scenarios.xlsx (a backup
   scenarios.xlsx.orig is written first):

     python ../stram_tests/make_scenarios.py

All commands below are run from the STraM folder with the environment active.
Results are written to stram_tests/out/.


TEST A  (about 50 single-scenario solves)
-----------------------------------------
  # lower bound: every scenario on its own (two workers shown; use more if you like)
  PESS=1 python ../stram_tests/testA_worker.py fuel_scenarios_25 ws 0 2 &
  PESS=1 python ../stram_tests/testA_worker.py fuel_scenarios_25 ws 1 2 &
  wait
  # upper bound: the plan from scenario BB evaluated in every scenario
  PESS=1 python ../stram_tests/testA_worker.py fuel_scenarios_25 eval 0 2 BB &
  PESS=1 python ../stram_tests/testA_worker.py fuel_scenarios_25 eval 1 2 BB &
  wait

  Use fuel_scenarios_16 for the 16-scenario tree (there is no BB scenario in
  it; use XY as the plan).  The last two arguments "i n" mean worker i of n.


TEST B
------
  python ../stram_tests/testB.py ws                 # each disruption with foresight
  python ../stram_tests/testB.py eval               # no-disruption plan under each disruption
  python ../stram_tests/testB.py sp N0,D2,D4,D5     # two-stage model, extensive form (about 5 GB)


TEST C
------
  # 1. plans that differ from the optimum
  python ../stram_tests/testC_plans.py NOINV ALLINV E97 E94 E103 NOTERM
  # 2. second-stage cost of every plan in every scenario (needs Test A's "ws" results)
  PLANS="WS_OO WS_BB WS_PP WS_OP WS_PO NOINV ALLINV E97 E94 E103 NOTERM"
  python ../stram_tests/testC_eval.py 0 2 $PLANS &
  python ../stram_tests/testC_eval.py 1 2 $PLANS &
  wait
  # 3. train the network, embed it, solve, save the plan as SUR1
  python ../stram_tests/testC_fit_embed.py SUR1 $PLANS
  # 4. true cost of the surrogate's plan
  python ../stram_tests/testC_eval.py 0 1 SUR1


FILES
-----
  stramlib.py          shared helpers (build data, solve, fix a plan, mean-CVaR)
  make_scenarios.py    adds 16- and 25-scenario trees and the disruption sheet
  testA_worker.py      Test A
  testB.py             Test B
  testC_plans.py       Test C, step 1
  testC_eval.py        Test C, steps 2 and 4
  testC_fit_embed.py   Test C, step 3
  Model_with_tests.py  STraM's Model.py with the changes listed above
