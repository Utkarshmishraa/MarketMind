"""T-2818 (5 Nov live-check review): before the open the morning brief marked yesterday's regime reading fresh while the
session plan marked the same reading stale (the session plan alone applied "older than the newest session"). Both now
read one rule (premarket_plan.regime_freshness). Fixture data, fixed clock, the real session calendar."""
from __future__ import annotations

from datetime import datetime

from ideas import premarket_plan as pp
from ideas.clock import IST

THU_PRE_OPEN = datetime(2026, 11, 5, 8, 40, tzinfo=IST)            # Thu 5 Nov 2026, a trading day, before the open
YESTERDAY = datetime(2026, 11, 4, 15, 20, tzinfo=IST).isoformat()  # Wednesday's reading
SAT = datetime(2026, 11, 7, 10, 0, tzinfo=IST)
FRI = datetime(2026, 11, 6, 15, 20, tzinfo=IST).isoformat()


def _plan(now, regime_at):
    return pp.build_plan({"regime": {"regime": "TRENDING_UP", "confidence": 0.7, "stale": False},
                          "regime_at": regime_at}, now)


def test_the_brief_and_the_session_plan_agree_on_yesterdays_reading():
    plan = _plan(THU_PRE_OPEN, YESTERDAY)
    brief, session = plan["morning_brief"]["bias"], plan["session_plan"]["bias"]
    assert session["stale"] is True
    assert brief["stale"] is True                       # old code: False (the brief kept the snapshot's own flag)
    assert plan["backdrop"]["regime"]["stale"] is True
    assert brief["stale_reason"] == session["stale_reason"] == "regime snapshot is from 2026-11-04, not the session of 2026-11-05"


def test_the_last_sessions_reading_is_fresh_on_a_weekend_in_both():
    plan = _plan(SAT, FRI)
    assert plan["morning_brief"]["bias"]["stale"] is False and plan["session_plan"]["bias"]["stale"] is False
    stale, why = pp.regime_freshness(FRI, True, SAT)
    assert stale is True and why == "regime snapshot marked stale"
