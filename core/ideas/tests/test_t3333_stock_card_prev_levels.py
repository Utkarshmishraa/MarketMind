"""T-3333: a stock card's 'previous day high/low' check reads the stock's previous session levels.

Live 12 Nov 2026 (found with T-3331): the slow pass warmed the previous-session levels (_prev) for the index targets
only, so every stock card said 'the previous session's high and low are not loaded'. The commit now loads them for a
new entry's underlying from the stored daily bars (no Kite read). SIMULATED data, fixed clock."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

from ideas.ideas import confirmation as cf
from ideas.ideas.service import IdeasService
from ideas.tests.test_t3331_stock_card_bars import AT, DAY, NOW, PARAMS, make_fake, make_idea

PREV = SimpleNamespace(session=date(2026, 11, 11), high=101.0, low=95.0, atr=2.0)


def with_daily(fake: SimpleNamespace, loads: list) -> SimpleNamespace:
    def load_prev(symbol, today):
        loads.append((symbol, today))
        return PREV if symbol == "SIM" else None
    fake._load_prev = load_prev
    return fake


def test_a_new_stock_entry_loads_the_previous_day_levels():
    """Old code: _prev holds no stock key, the check says 'not loaded'."""
    loads: list = []
    fake, idea = with_daily(make_fake(), loads), make_idea()
    asyncio.run(IdeasService._read_card_bars(fake, [idea], NOW, PARAMS))
    IdeasService._stamp_confirmation(fake, [idea], set(), NOW, PARAMS)
    assert loads == [("SIM", DAY)]
    assert "previous session's high and low are not loaded" not in str(idea.events[0].detail[cf.KEY])


def test_a_stock_tried_today_is_not_read_again_and_missing_levels_stay_missing():
    """A stock with no usable daily history keeps saying not loaded (nothing invented), read once a day."""
    loads: list = []
    fake = with_daily(make_fake(), loads)
    other = make_idea()
    other.symbol = "NODAILY"
    for minutes in (0, 1):
        asyncio.run(IdeasService._read_card_bars(fake, [other], NOW + timedelta(minutes=minutes), PARAMS))
    assert loads == [("NODAILY", DAY)]
    assert fake._prev[("NODAILY", DAY)] is None


def test_an_entry_of_an_earlier_day_loads_nothing():
    loads: list = []
    fake = with_daily(make_fake(), loads)
    asyncio.run(IdeasService._read_card_bars(fake, [make_idea(AT - timedelta(days=1))], NOW, PARAMS))
    assert loads == []
