"""Audit Q-008 (K4): a bar that OPENS beyond the stop (a gap through it) fills at the open, the worse price, not at the
stop. Same policy as replay_lab/outcomes.py (``min(stop, bar.open)``). Targets still book at the target."""
from datetime import date, datetime

from orchestrator.ideas.lifecycle import open_idea, step_equity, step_option, stop_fill
from orchestrator.ideas.series import IST
from orchestrator.tests.test_ideas_engine import PARAMS, bar, ctx, equity_idea, option_idea

PREV = ctx(close=342.75, ema20=329.5, ema50=310.1, ema200=251.7, ll20=301.1, hh50=350.95, hh252=350.95, atr=13.85)


def _params(convert=False):
    p = dict(PARAMS)
    p["equity"] = dict(PARAMS["equity"], convert_on_flash_stop=convert)
    return p


def test_long_option_gapping_through_the_stop_exits_at_the_open():
    idea = option_idea()                                    # entry 51, stop 42
    events = step_option(idea, bar(20, 38.0, 39.0, 36.0, 37.0, 1), 5, PARAMS)
    assert events[0].type == "STOP_HIT" and events[0].price == 38.0
    assert events[0].detail["return_pct"] == idea.move_pct(38.0)


def test_long_option_trading_down_through_the_stop_exits_at_the_stop():
    idea = option_idea()
    events = step_option(idea, bar(20, 45.0, 46.0, 40.0, 41.0, 1), 5, PARAMS)
    assert events[0].type == "STOP_HIT" and events[0].price == 42.0


def test_long_equity_gap_down_exits_at_the_open():
    idea = equity_idea()                                    # BUY, stop 326.2, target 357.15
    events = step_equity(idea, bar(5, 320.0, 322.0, 318.0, 321.0, 1, day=date(2026, 9, 24), span=15), 15, PREV,
                         _params(), can_convert=False)
    assert events[-1].type == "STOP_HIT" and events[-1].price == 320.0
    assert idea.realised_legs[-1]["exit"] == 320.0


def test_short_equity_gap_up_exits_at_the_open_and_targets_stay_at_target():
    short = open_idea(idea_id="s1", kind="EQUITY", symbol="M", side="SELL", family="PULLBACK", horizon="FLASH",
                      entry=100.0, entry_at=datetime(2026, 9, 23, 15, 0, tzinfo=IST), stop=105.0, targets=[95.0],
                      reasons=["r"], opened_session=date(2026, 9, 23))
    events = step_equity(short, bar(5, 108.0, 109.0, 107.0, 108.5, 1, day=date(2026, 9, 24), span=15), 15, PREV,
                         _params(), can_convert=False)
    assert events[-1].type == "STOP_HIT" and events[-1].price == 108.0
    gap_target = open_idea(idea_id="s2", kind="EQUITY", symbol="M", side="SELL", family="PULLBACK", horizon="FLASH",
                           entry=100.0, entry_at=datetime(2026, 9, 23, 15, 0, tzinfo=IST), stop=105.0, targets=[95.0],
                           reasons=["r"], opened_session=date(2026, 9, 23))
    events = step_equity(gap_target, bar(5, 92.0, 93.0, 91.0, 92.5, 1, day=date(2026, 9, 24), span=15), 15, PREV,
                         _params(), can_convert=False)
    assert events[-1].type == "TARGET_HIT" and events[-1].price == 95.0      # conservative: the target, not the open


def test_stop_fill_policy():
    b = bar(1, 90.0, 91.0, 89.0, 90.5, 1)
    assert stop_fill(95.0, b, True) == 90.0 and stop_fill(85.0, b, True) == 85.0
    assert stop_fill(85.0, b, False) == 90.0 and stop_fill(95.0, b, False) == 95.0
