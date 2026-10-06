"""Agent H: what the production de-duplication (policy.silence_duplicate_options, apply_staged_budget,
apply_notification_budget) does with conflicting ideas on ONE underlying in ONE session. Pure functions, no I/O.
Run: python docs/audit/2026-10/tools/H/h5_cross_pathway_dedup.py
"""
import sys
from datetime import date, datetime

sys.path.insert(0, r"D:\Projects\MarketMind\mia")
from orchestrator.ideas.lifecycle import Idea  # noqa: E402
from orchestrator.ideas.params import load_params  # noqa: E402
from orchestrator.ideas.policy import apply_notification_budget, apply_staged_budget, silence_duplicate_options  # noqa: E402
from orchestrator.ideas.series import IST  # noqa: E402

S = date(2026, 10, 1)
params = load_params()


def at(h, m):
    return datetime(2026, 10, 1, h, m, tzinfo=IST)


def opt(fam, side, h, m, sym="ABC"):
    i = Idea(idea_id=f"{fam}-{side}", kind="OPTION", symbol=sym, side="BUY", family=fam, horizon="OPTION", entry=10,
             entry_at=at(h, m), stop=8, targets=[12, 13, 14], reasons=[], opened_session=S,
             contract={"option_type": side, "label": f"{sym} {side}"}, underlying_invalidation=None, status="ACTIVE")
    typ = "IDEA" if fam.startswith("STAGED") else "NEW_IDEA"
    i.emit(typ, at(h, m), 10, level=100, spot=101)
    return i


def eq(side, h, m, sym="ABC"):
    i = Idea(idea_id=f"EQ-{side}", kind="EQUITY", symbol=sym, side=side, family="BREAKOUT", horizon="FLASH", entry=100,
             entry_at=at(h, m), stop=97, targets=[103], reasons=[], opened_session=S, score=80, status="ACTIVE")
    i.emit("NEW_IDEA", at(h, m), 100)
    return i


cases = {
    "staged CE 10:00 + intraday-option PE 11:00 (opposite directions)": [opt("STAGED_BREAKOUT", "CE", 10, 0), opt("INTRADAY_BREAKDOWN", "PE", 11, 0)],
    "staged CE 10:00 + staged PE 13:00 (same engine, opposite)": [opt("STAGED_BREAKOUT", "CE", 10, 0), opt("STAGED_BREAKDOWN", "PE", 13, 0)],
    "staged CE 10:00 + intraday-option CE 10:30 (same direction)": [opt("STAGED_BREAKOUT", "CE", 10, 0), opt("INTRADAY_BREAKOUT", "CE", 10, 30)],
    "equity SELL 10:00 + staged CE 10:15 (stock short vs call buy)": [eq("SELL", 10, 0), opt("STAGED_BREAKOUT", "CE", 10, 15)],
}
for name, ideas in cases.items():
    for i in ideas:
        i.notify = True
    apply_notification_budget([i for i in ideas if not i.family.startswith("STAGED")], params)
    apply_staged_budget(ideas, params, {"ABC": "X"})
    silence_duplicate_options(ideas)
    shown = [f"{i.family}/{(i.contract or {}).get('option_type', i.side)}" for i in ideas
             if i.notify and not any(e.event_id in i.silent_events for e in i.events)]
    print(f"{name}:\n    reaches the inbox -> {shown}")
print("\nNote: the signal-engine family (INTRADAY_44EMA_PULLBACK, submit mode) is saved by signal_router.handle ->"
      " live.save_ideas directly (signal_router.py:351) without any of these three functions.")
