"""T-2040: per-condition near misses of the index staged watch rule (6 index ideas in 7 sessions, and no record of what
blocked the rest: docs/reviews/2026-10-26-alert-outcomes.md).

staged.watch_near_miss names, from the same loop as find_watch, the first watch condition a side did not meet on the
bars so far: the previous-day level (never a close beyond it, with how close it came), the hold (beyond it, never for
watch_hold_minutes), the start / latest time (held only outside the window) or VWAP (stocks). journal.record_near_miss
appends a row to index_near_misses only when that condition changes in a session, so Monday's live passes leave the
sequence. Old code: neither existed; find_watch only answered None. SIMULATED bars, fixed clock; no Kite, no orders."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ideas.ideas import journal, staged
from ideas.ideas.equity import DailyContext
from ideas.ideas.params import load_params
from ideas.ideas.series import IST, Bar
from ideas.ideas.store import IdeaStore

STAGED = dict(load_params()["staged"])
DAY = date(2026, 11, 2)                                   # a Monday session (SIMULATED)
PREV = DailyContext(symbol="NIFTY 50", session=date(2026, 10, 30), open=24_300.0, high=24_400.0, low=24_200.0,
                    close=24_350.0, volume=0.0, ema9=None, ema20=None, ema50=None, ema200=None, rsi=None, atr=200.0,
                    macd_hist=None, volume_ratio=None, avg_volume20=None, turnover_cr=None, hh20=24_400.0, hh50=24_400.0,
                    hh252=24_400.0, ll20=24_200.0, ll50=24_200.0, low3=24_200.0, high3=24_400.0, ret20=None, sessions=30)


def _bars(closes: list[float], start=(9, 15)) -> list[Bar]:
    t0 = datetime(DAY.year, DAY.month, DAY.day, *start, tzinfo=IST)
    return [Bar(t0 + timedelta(minutes=i), c - 2, c + 3, c - 3, c, 0) for i, c in enumerate(closes)]


def test_never_beyond_the_previous_day_level_says_how_close_it_came():
    trace = staged.watch_near_miss("NIFTY 50", PREV, _bars([24_350 + i for i in range(40)]), "CE", STAGED)
    assert trace["blocked_by"] == "previous_day_level" and trace["formed"] is False
    assert trace["level"] == 24_400.0 and trace["closest_points"] == 11.0 and trace["closest_atr"] == 0.055


def test_beyond_but_not_for_the_hold_minutes():
    hold = STAGED["watch_hold_minutes"]
    closes = [24_380] * 35 + [24_410] * (hold - 3) + [24_390] * 10      # from 09:50, inside the window
    trace = staged.watch_near_miss("NIFTY 50", PREV, _bars(closes), "CE", STAGED)
    assert trace["blocked_by"] == "hold" and trace["best_hold_minutes"] == hold - 3 and trace["hold_minutes"] == hold


def test_held_only_before_the_start_time():
    hold = STAGED["watch_hold_minutes"]
    closes = [24_410] * (hold + 2) + [24_390] * 40                     # held from 09:15, back below before 09:45
    trace = staged.watch_near_miss("NIFTY 50", PREV, _bars(closes), "CE", STAGED)
    assert trace["blocked_by"] == "start_time" and staged.find_watch("NIFTY 50", PREV, _bars(closes), "CE", STAGED) is None


def test_a_formed_setup_is_not_a_near_miss_and_find_watch_is_unchanged():
    hold = STAGED["watch_hold_minutes"]
    closes = [24_380] * 35 + [24_410] * (hold + 1)
    setup = staged.find_watch("NIFTY 50", PREV, _bars(closes), "CE", STAGED)
    trace = staged.watch_near_miss("NIFTY 50", PREV, _bars(closes), "CE", STAGED)
    assert setup is not None and trace["formed"] is True and trace["blocked_by"] is None
    assert set(staged.NEAR_MISS_CONDITIONS) >= {"previous_day_level", "hold", "start_time", "latest_time", "vwap"}


def test_a_row_is_written_only_when_the_blocking_condition_changes(tmp_path):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    at = datetime(2026, 11, 2, 10, 0, tzinfo=IST)
    level = {"side": "CE", "blocked_by": "previous_day_level", "closest_points": 11.0}
    assert journal.record_near_miss(store, "NIFTY 50", level, at, DAY) is True
    assert journal.record_near_miss(store, "NIFTY 50", {**level, "closest_points": 5.0}, at + timedelta(minutes=1), DAY) is False
    assert journal.record_near_miss(store, "NIFTY 50", {"side": "CE", "blocked_by": "hold", "best_hold_minutes": 4},
                                    at + timedelta(minutes=2), DAY) is True
    assert journal.record_near_miss(store, "NIFTY 50", {"side": "PE", "blocked_by": "previous_day_level"}, at, DAY) is True
    assert journal.record_near_miss(store, "NIFTY 50", {"side": "CE", "blocked_by": None, "formed": True},
                                    at + timedelta(minutes=9), DAY) is True
    rows = journal.near_misses(store, DAY)
    assert [(r["side"], r["blocked_by"]) for r in rows] == [("CE", "previous_day_level"), ("CE", "hold"),
                                                           ("PE", "previous_day_level"), ("CE", None)]
    assert rows[1]["trace"]["best_hold_minutes"] == 4
    assert journal.near_misses(store, date(2026, 11, 3)) == []
