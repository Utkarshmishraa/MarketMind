"""T-2811: an intraday session whose bars are another instrument's (NIFTY NEXT 50 5-minute Oct 2016 - Jan 2019 at
about 1/10 then 1/2 of its daily closes; PIIND 5-minute Dec 2018 at about 1/9) is refused whole by the read path and
labelled in the coverage report. Old code: only the bars at a jump were refused and the rest of each such day (a whole
day at the wrong level: nothing) was replayed. SIMULATED bars in a temporary data root; no Kite, no clock."""
from __future__ import annotations

from datetime import date

from backtest.core import load_config
from backtest.core.data import Cache, foreign_sessions
from backtest.tests.test_t2799_night_cache_validity import _daily, _own, five_minute
from backtest.tools import coverage_report as cr

BAD, GOOD = date(2018, 12, 4), date(2018, 12, 7)


def _store(root, bad_price: float = 92.0) -> None:
    _own(root, "day", "PIIND", [r for d in (BAD, GOOD) for r in _daily(d, 830.0, 1)])
    _own(root, "5minute", "PIIND", five_minute(BAD, price=bad_price) + five_minute(GOOD, price=830.0))


def test_a_session_at_another_price_level_is_refused_whole_and_labelled(tmp_path):
    _store(tmp_path)
    cache = Cache(tmp_path, load_config())
    got = cache.candles("5minute", "PIIND")
    assert {r[0][:10] for r in got} == {GOOD.isoformat()} and len(got) == 75
    dropped = cache.refused[("5minute", "PIIND")]
    assert dropped["foreign_sessions"] == 1 and dropped["foreign_bars"] == 75 and dropped["invalid"] == 0
    assert dropped["foreign_first"] == dropped["foreign_last"] == BAD.isoformat()
    assert dropped["foreign_sample"].startswith("close 92.5 at 09:15 outside the daily bar's range")
    assert ("day", "PIIND") not in cache.refused   # the daily series itself is untouched


def test_a_session_inside_its_daily_range_or_without_a_daily_bar_is_kept(tmp_path):
    _store(tmp_path, bad_price=830.0)
    assert len(Cache(tmp_path, load_config()).candles("5minute", "PIIND")) == 150
    rows = five_minute(BAD, price=92.0)
    assert foreign_sessions(rows, {}) == {}                                   # no daily bar: not judged here
    assert foreign_sessions(rows, {BAD.isoformat(): (80.0, 100.0)}) == {}
    # within the one jump limit (20 %) of the day's low..high: kept (T-2807: the bar lows of 91 too); beyond it: refused
    assert foreign_sessions(rows, {BAD.isoformat(): (109.0, 120.0)}) == {}
    assert BAD.isoformat() in foreign_sessions(rows, {BAD.isoformat(): (120.0, 130.0)})


def test_the_coverage_report_names_the_refused_sessions(tmp_path):
    _store(tmp_path)
    rows = cr.symbol_rows(Cache(tmp_path, load_config()), "PIIND", ["day", "5minute"], cr.Calendar())
    merged = [r for r in rows if r["dataset"] == cr.MERGED and r["interval"] == "5minute"][0]
    assert merged["foreign_sessions"] == 1 and merged["foreign_bars"] == 75
    report = {"generated_at": "-", "data_root": str(tmp_path), "point_in_time": {}, "summary": cr.summarise(rows),
              "rows": rows}
    assert "refused as another instrument's bars: 1 sessions (75 bars) 2018-12-04..2018-12-04" in cr.text(report)
