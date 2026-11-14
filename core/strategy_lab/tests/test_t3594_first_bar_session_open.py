"""T-3594: strategy_lab's s01_orb reads the session open from the one session owner (shared.session.grid_open), not a
hard-coded 09:15. Fixed dates, synthetic bars; the committed schedule (Muhurat 8 Nov 2026 opens at 14:20, NSE/CMTR/76941)."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import shared.session
from strategy_lab.spec import load_specs
from strategy_lab.strategies import Bar5, BarView, s01_orb

IST = timezone(timedelta(hours=5, minutes=30))
SPECS, _ = load_specs()
OR3 = [(100, 101, 99, 100, 1000), (100, 101.5, 99.5, 101, 1000), (101, 101.2, 99.8, 100.5, 1000)]
BREAK = OR3 + [(100.5, 101.3, 100.2, 101.0, 900), (101.0, 102.5, 100.9, 102.2, 2500)]


def _view(start: datetime, seq) -> BarView:
    bars = tuple(Bar5(start + timedelta(minutes=5 * i), o, h, l, c, v) for i, (o, h, l, c, v) in enumerate(seq))
    return BarView(symbol="RELIANCE", kind="STOCK", bars=bars, atr=2.0, ema9=None, ema21=None, ema44=None, rsi=55.0,
                   vol_mean=1000.0, trend15=None)


def _close(v: BarView) -> datetime:
    return v.bars[-1].ts_open + timedelta(minutes=5)


def test_first_bar_of_a_special_session_is_its_own_open_not_0915():
    opened = datetime(2026, 11, 8, 14, 20, tzinfo=IST)
    assert shared.session.grid_open(opened.date()) == opened.time()     # the schedule's Muhurat open
    v = _view(opened, BREAK)
    spec = replace(SPECS["S01_ORB"], params={**SPECS["S01_ORB"].params, "last_entry": "15:30"})
    d = s01_orb(spec, v, _close(v))
    assert d is not None and d.status == "CANDIDATE"                     # old code: None (first bar not 09:15)


def test_a_0915_first_bar_on_the_special_session_is_not_its_opening_range():
    v = _view(datetime(2026, 11, 8, 9, 15, tzinfo=IST), BREAK)
    assert s01_orb(SPECS["S01_ORB"], v, _close(v)) is None               # old code: a CANDIDATE on 09:15 bars


def test_a_regular_day_still_opens_at_its_era_open():
    v = _view(datetime(2026, 11, 13, 9, 15, tzinfo=IST), BREAK)
    assert s01_orb(SPECS["S01_ORB"], v, _close(v)).status == "CANDIDATE"
