"""Agent B MODELLED check: linear delta x move vs full BS reprice at the technical stop (audit tool).

System choices: NIFTY ~22,500, index strike = nearest 100-strike ITM (ideas/staged.py choose_staged_contract),
stop = 0.44 x ATR (ideas.yaml staged.stop_atr), targets 0.28/0.52/0.76 x ATR, IV from chain. ATR assumed 1.0 %
of spot (225 pts) -- MODELLED, state as such. Theta under calendar time (production) and trading time (375-min
sessions) for the holding period. Run: python docs/audit/2026-10/tools/B/stop_risk_model.py
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bs_oracle import oracle  # noqa: E402

S, R, LOT, ATR = 22500.0, 0.065, 65, 225.0
print("strike  dteCal  IV   hold  delta  | loss delta*move | BS reprice cal-time | BS reprice trading-time | lin/cal  lin/trd")
for K in (22400, 22500):
    for dte_cal, dte_trd in ((2, 1), (4, 2), (7, 5)):
        for vol in (0.11, 0.15, 0.20):
            for hold in (30, 120):
                T = (dte_cal - 0.25) / 365      # entry at ~ 11:30 on day 0; expiry 15:30
                o = oracle(S, K, T, vol, R, "CE")
                move = 0.44 * ATR
                lin = abs(o["delta"]) * move * LOT
                Tcal = T - hold / (365 * 1440)
                rem_trd_min = dte_trd * 375 + 240
                Ttrd = T * (1 - hold / rem_trd_min)
                cal = (o["price"] - oracle(S - move, K, Tcal, vol, R, "CE")["price"]) * LOT
                trd = (o["price"] - oracle(S - move, K, Ttrd, vol, R, "CE")["price"]) * LOT
                print(f"{K} {dte_cal:5d} {vol:5.2f} {hold:5d} {o['delta']:6.3f} | {lin:10.0f} | {cal:10.0f} | {trd:10.0f} |"
                      f" {lin / cal:6.2f} {lin / trd:6.2f}")
print("\nPremium target mapping (staged_levels prices targets at ENTRY time; real hit comes later):")
print("strike dteCal IV  T1 prem@entry-time  T1 prem after 60/120 min trading-time  shortfall%")
for K in (22400,):
    for dte_cal, dte_trd in ((2, 1), (4, 2), (7, 5)):
        for vol in (0.11, 0.15):
            T = (dte_cal - 0.25) / 365
            p0 = oracle(S, K, T, vol, R, "CE")["price"]
            up = S + 0.28 * ATR
            t1 = oracle(up, K, T, vol, R, "CE")["price"]
            later = [oracle(up, K, T * (1 - h / (dte_trd * 375 + 240)), vol, R, "CE")["price"] for h in (60, 120)]
            print(f"{K} {dte_cal:4d} {vol:4.2f} entry {p0:7.2f} T1 {t1:7.2f}  -> {later[0]:7.2f} / {later[1]:7.2f}"
                  f"  gain shortfall {100 * (t1 - later[0]) / (t1 - p0):5.1f}% / {100 * (t1 - later[1]) / (t1 - p0):5.1f}%")
