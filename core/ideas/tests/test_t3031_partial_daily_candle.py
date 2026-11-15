"""T-3031: a partial daily candle (read before the close, so its running close sits on the high) never becomes the
previous session's levels. Live 4 Nov 2026: the stored NIFTY plan showed previous close = previous-day high 23,810.85.
SIMULATED bars, fixed dates."""
from __future__ import annotations

from datetime import date, datetime

from shared.session import IST
from shared.contracts.bar import Bar
from ideas.premarket_plan import backdrop_index, previous_session_levels

TODAY = date(2026, 11, 4)


def _bar(day: date, o: float, h: float, l: float, c: float) -> Bar:
    return Bar(datetime.combine(day, datetime.min.time(), IST), o, h, l, c, 0.0)


def test_a_partial_candle_whose_close_is_its_high_is_refused():
    bars = [_bar(date(2026, 10, 31), 23600.0, 23700.0, 23550.0, 23650.0),
            _bar(date(2026, 11, 3), 23700.0, 23810.85, 23690.0, 23810.85)]
    assert previous_session_levels(bars, TODAY) is None


def test_the_plan_then_reads_levels_unavailable_not_the_high_as_close():
    bars = [_bar(date(2026, 11, 3), 23700.0, 23810.85, 23690.0, 23810.85)]
    out = backdrop_index("NIFTY", None, None, previous_session_levels(bars, TODAY))
    assert out["pdc"] is None and out["pdh"] is None and out["levels_source"] is None


def test_a_closed_candle_still_gives_the_levels():
    bars = [_bar(date(2026, 11, 3), 23700.0, 23810.85, 23690.0, 23760.4)]
    assert previous_session_levels(bars, TODAY) == {"pdh": 23810.85, "pdl": 23690.0, "pdc": 23760.4, "session": "2026-11-03"}
