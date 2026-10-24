"""T-1528: the day's NIFTY index plan (the 09:30 INDEX_PLAN inbox row) defined once.

The live pass (ideas/service.py `_post_index_plan`), the premarket plan's read model (premarket_plan.py) and the staged
replay (replay_lab/staged_replay.py) built the event id three times and hard-coded the 09:30 window and the 15-bar
minimum; if the id drifted, the plan card silently said "no plan recorded". Every reader and writer uses these.
Display / record facts only: nothing here approves, sizes or places a trade.
"""
from __future__ import annotations

from datetime import date, datetime, time

from orchestrator.ideas.series import IST

INDEX_PLAN_SYMBOL = "NIFTY"
PLAN_AT = time(9, 30)            # the plan is set from the bars before this IST time (the opening 15 minutes)
MIN_OPENING_BARS = 15            # one-minute bars needed before PLAN_AT; fewer = no plan that day


def index_plan_event_id(day: date, symbol: str = INDEX_PLAN_SYMBOL) -> str:
    """The inbox id the day's plan is recorded under: INDEX_PLAN:<symbol>:<YYYY-MM-DD>."""
    return f"INDEX_PLAN:{symbol}:{day.isoformat()}"


def plan_at(day: date) -> datetime:
    """The plan's moment: PLAN_AT IST on that day."""
    return datetime.combine(day, PLAN_AT, IST)
