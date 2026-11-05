"""T-2807: a session whose bar has an open, high or low far outside the daily bar's range (PIIND 09:15 open 79.35 with
close 852; single-bar wicks a few thousand times or a twentieth of the level) is refused whole, the same rule T-2811
applies to the closes (``foreign_sessions``), and counted in ``Cache.refused``. Old code judged only the closes, so
these sessions were replayed. SIMULATED bars in a temporary data root; no Kite, no clock."""
from __future__ import annotations

from datetime import date

import pytest

from backtest.core import load_config
from backtest.core.data import Cache, foreign_sessions
from backtest.tests.test_t2799_night_cache_validity import _daily, _own, five_minute

BAD, GOOD = date(2018, 12, 4), date(2018, 12, 7)
BAND = {BAD.isoformat(): (840.0, 860.0)}


def _rows(**first) -> list[list]:
    rows = five_minute(BAD, price=850.0)
    rows[0] = [rows[0][0], first.get("open", 850.0), first.get("high", 851.0), first.get("low", 849.0),
               first.get("close", 850.5), rows[0][5]]
    return rows


@pytest.mark.parametrize("bad,name", [({"open": 79.35, "low": 79.35}, "open"), ({"high": 850.0 * 3500}, "high"),
                                      ({"low": 850.0 * 0.05}, "low")])
def test_a_bar_price_far_outside_the_daily_range_refuses_the_session(bad, name):
    got = foreign_sessions(_rows(**bad), BAND)
    assert list(got) == [BAD.isoformat()]
    assert got[BAD.isoformat()].startswith(f"{name} ") and "at 09:15 outside the daily bar's range 840..860" in got[
        BAD.isoformat()]


def test_prices_inside_the_jump_limit_are_kept():
    assert foreign_sessions(_rows(open=845.0, high=870.0, low=830.0), BAND) == {}


def test_the_read_path_refuses_and_counts_the_bad_first_bar_session(tmp_path):
    _own(tmp_path, "day", "PIIND", [r for d in (BAD, GOOD) for r in _daily(d, 850.0, 1)])
    bad_day = five_minute(BAD, price=850.0)
    bad_day[0] = [bad_day[0][0], 79.35, 852.0, 79.35, 852.0, 10]
    _own(tmp_path, "5minute", "PIIND", bad_day + five_minute(GOOD, price=850.0))
    cache = Cache(tmp_path, load_config())
    got = cache.candles("5minute", "PIIND")
    assert {r[0][:10] for r in got} == {GOOD.isoformat()}
    dropped = cache.refused[("5minute", "PIIND")]
    assert dropped["foreign_sessions"] == 1 and dropped["foreign_bars"] == 75
    assert dropped["foreign_sample"].startswith("open 79.35 at 09:15")
