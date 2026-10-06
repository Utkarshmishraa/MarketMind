"""Agent Q, attack Q4: a bar that opens BEYOND the stop (gap) and a bar spanning stop and target.
Compares the LIVE idea lifecycle (orchestrator/ideas/lifecycle.step_option / step_equity, which writes the STOP_HIT
event and its return_pct to the inbox, idea outcomes and the IDEAS daily-loss source) with the replay labeller
(replay_lab/outcomes.label_option_trade) and with the fill a market order would actually get (the open).
Run: cd D:/Projects/MarketMind/mia && python ../docs/audit/2026-10/tools/Q/q4_gap_through_stop.py
"""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "mia"))
from orchestrator.ideas.lifecycle import open_idea, step_option, step_equity  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402
from replay_lab.outcomes import label_option_trade, load_costs  # noqa: E402

P = load_params()
T0 = datetime(2026, 10, 7, 10, 0, tzinfo=IST)


def opt_idea():
    return open_idea(idea_id="q4", kind="OPTION", symbol="NIFTY", side="BUY", family="Q4", horizon="OPTION",
                     entry=100.0, entry_at=T0, stop=85.0, targets=[115.0, 122.5, 130.0], reasons=["SIMULATED"],
                     opened_session=T0.date(), contract={"option_type": "CE", "lot_size": 65})


cases = [
    ("G1 option gaps from 98 to open 60 (through stop 85)", [Bar(T0 + timedelta(minutes=1), 60.0, 62.0, 55.0, 58.0, 1000)]),
    ("G2 option bar spans stop and T1 (open 100, low 80, high 120)", [Bar(T0 + timedelta(minutes=1), 100.0, 120.0, 80.0, 118.0, 1000)]),
    ("G3 option gaps UP through T1 and T2 (open 125)", [Bar(T0 + timedelta(minutes=1), 125.0, 126.0, 124.0, 125.0, 1000)]),
]
print("case | live event: type @ price (return%) | labeller exit | realistic fill | live understates loss by (Rs/lot 65)")
for name, bars in cases:
    idea = opt_idea()
    ev = []
    for b in bars:
        ev += step_option(idea, b, 1, P)
    lab = label_option_trade(100.0, 85.0, [115.0, 122.5, 130.0], 65, bars, T0, load_costs(), rules={"ambiguous_bar_rule": "stop_first"}) \
        if "label_option_trade" in globals() else None
    live = [(e.type, e.price, e.detail.get("return_pct")) for e in ev]
    real = bars[0].open if bars[0].open < 85 else None
    under = (85.0 - real) * 65 if real else 0
    print(f"{name} | {live} | {lab.get('exit_reason') if lab else None} @ {lab.get('exit_price') if lab else None} | "
          f"{real if real else '-'} | {under:,.0f}")

# equity overnight gap: long stock entry 100, stop 95, next session opens 88
idea = open_idea(idea_id="q4e", kind="EQUITY", symbol="X", side="BUY", family="Q4", horizon="SHORT_TERM",
                 entry=100.0, entry_at=T0, stop=95.0, targets=[108.0], reasons=["SIMULATED"], opened_session=T0.date())
from orchestrator.ideas.equity import DailyContext  # noqa: E402
prev = DailyContext("X", T0.date(), 100, 101, 99, 100, 1e6, 100, 100, 100, 100, 50, 1.0, 0, 1.0,
                    1e6, 100.0, 101, 101, 101, 99, 99, 99, 101, 0.0, 300)
ev = step_equity(idea, Bar(T0 + timedelta(days=1, minutes=-45), 88.0, 89.0, 87.0, 88.5, 1e5), 15, prev, P, can_convert=False)
print("G4 equity overnight gap 100 -> open 88 (stop 95) |", [(e.type, e.price, e.detail.get("return_pct")) for e in ev],
      "| realistic fill 88 (-12%)")
