"""T-1007: the watch-then-pullback entry fires on the 5-minute bars the 10-year backtest has. SIMULATED bars only.
Before: entry_rule last_5m_high needs five consecutive 1-minute bars, so 5-minute bars (presented as one "last minute"
each) never formed a bucket and plan_idea returned None for every watch (all index ideas, all non-surge stock ideas)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.staged import StagedSetup, plan_idea
from replay_lab.backtest.engine import as_last_minute, staged_params_for_bars

DAY = date(2026, 10, 14)


def five_minute_premium() -> list[Bar]:
    """5-minute premium bars from 10:00: climb to a 120 high, then a close of 100 (a >6% pullback)."""
    start = datetime(2026, 10, 14, 10, 0, tzinfo=IST)
    closes = [(100, 110, 99, 108), (108, 120, 107, 118), (118, 119, 99, 100), (100, 104, 98, 103)]
    return [Bar(start + timedelta(minutes=5 * i), o, h, low, c, 1000) for i, (o, h, low, c) in enumerate(closes)]


def setup() -> StagedSetup:
    s = StagedSetup("NIFTY 50", "CE", DAY, 22000.0)
    s.watch_at = datetime(2026, 10, 14, 10, 5, tzinfo=IST)
    return s


def test_t1007_pullback_entry_fires_on_five_minute_bars():
    staged = load_params()["staged"]
    premium = as_last_minute(five_minute_premium(), 5)
    # the old behaviour: the unadjusted parameters find no 5-minute bucket in coarse bars
    assert plan_idea(setup(), premium, staged) is None
    plan = plan_idea(setup(), premium, staged_params_for_bars(staged, 5))
    assert plan is not None
    at, entry, basis = plan
    assert at == datetime(2026, 10, 14, 10, 15, tzinfo=IST)            # the close of the bar that pulled back
    assert entry > 119.0 and "premium high" in basis                    # just above the last completed bar's high


def test_t1007_one_minute_bars_keep_the_live_rule():
    staged = load_params()["staged"]
    assert staged_params_for_bars(staged, 1) is staged
    assert staged_params_for_bars({**staged, "entry_rule": "session_high"}, 5)["entry_rule"] == "session_high"
