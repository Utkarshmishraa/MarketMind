"""T-2799: the series the replay reads pass THE one validity check (data_quality.split_valid, the minute archive's)
and start where the instrument's own series starts. SIMULATED bars in a temporary data root; no Kite, no clock.

Old code: ``Cache.candles`` merged the night cache and the evening caches without any check, so 453 invalid 5-minute
bars (open 0 on 2018-12-14 ...) and 8 invalid daily bars were replayed, and bars from before a listing or under a
reused instrument token (RAINBOW x680 after a 721-session hole, DELHIVERY x86, KFINTECH x27, IRFC x0.028) were mixed
into the instrument's series.
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, time, timedelta

from ideas.ideas.series import IST
from backtest.core import load_config
from backtest.core import data as bt
from backtest.core.data import Cache
from backtest.tools import coverage_report as cr

DAY = date(2024, 10, 7)   # a Monday of a verified year, pre-CAS era (stocks 09:15-15:30)


def k(d: date, hh: int = 0, mm: int = 0) -> str:
    return datetime.combine(d, time(hh, mm), IST).strftime("%Y-%m-%dT%H:%M:%S%z")


def five_minute(d: date, n: int = 75, price: float = 100.0) -> list[list]:
    out = []
    for i in range(n):
        m = 9 * 60 + 15 + 5 * i
        out.append([k(d, m // 60, m % 60), price, price + 1, price - 1, price + 0.5, 10])
    return out


def _own(root, kind: str, symbol: str, rows: list[list]) -> None:
    folder = root / "backtest" / kind / symbol
    folder.mkdir(parents=True, exist_ok=True)
    by_year: dict[str, list] = {}
    for r in rows:
        by_year.setdefault(r[0][:4], []).append(r)
    for year, part in by_year.items():
        with gzip.open(folder / f"{year}.json.gz", "wt", encoding="utf-8") as h:
            json.dump({"year": int(year), "candles": part}, h)
    (folder / "meta.json").write_text(json.dumps({"symbol": symbol, "source": "KITE_HISTORICAL"}), encoding="utf-8")


def test_invalid_night_cache_bars_never_reach_the_replay(tmp_path):
    rows = five_minute(DAY)
    rows[3] = [rows[3][0], 0, 101, 0, 100.5, 10]           # open 0 (as 2018-12-14 in the report)
    rows[7] = [rows[7][0], 100, 99, 101, 100, 10]          # high below low
    rows.append([k(DAY, 16, 0), 100, 101, 99, 100, 10])    # after the close
    _own(tmp_path, "5minute", "TEST", rows)
    cache = Cache(tmp_path, load_config())
    got = cache.candles("5minute", "TEST")
    assert len(got) == 73 and all(r[1] > 0 and r[2] >= r[3] for r in got)
    assert cache.refused[("5minute", "TEST")]["invalid"] == 3
    assert len(cache.bars("5minute", "TEST")) == 73


def test_daily_stock_bars_pass_the_same_check(tmp_path):
    _own(tmp_path, "day", "TEST", [[k(DAY), 100, 101, 99, 100, 5], [k(DAY + timedelta(days=1)), 0, 0, 0, 0, 5],
                                   [k(DAY + timedelta(days=2)), 100, 101, 99, 100, 0]])   # zero daily volume
    cache = Cache(tmp_path, load_config())
    assert [r[0][:10] for r in cache.candles("day", "TEST")] == [DAY.isoformat()]
    assert cache.refused[("day", "TEST")]["invalid"] == 2


def test_index_bars_are_kept_to_the_cm_noncas_close_and_options_are_not_checked():
    config = load_config()
    index = "NIFTY 50"
    assert bt._is_index(config, index)
    cas = date(2026, 10, 7)   # CAS era: the INDEX window ends 15:15, Kite serves index bars to 15:29
    rows = five_minute(cas, 75)
    kept, refused = bt.valid_candles(rows, "5minute", True)
    assert len(kept) == 75 and refused == []
    assert len(bt.valid_candles(rows, "5minute", False)[0]) < 75          # a stock's bars end at its own close
    premiums = [[k(cas, 9, 15), 0.05, 0.05, 0.05, 0.05, 0]]
    assert bt.valid_candles(premiums, "options_minute", False) == (premiums, [])


def _daily(d: date, price: float, n: int) -> list[list]:
    out, day = [], d
    while len(out) < n:
        if day.weekday() < 5:
            out.append([k(day), price, price * 1.01, price * 0.99, price, 1000])
        day += timedelta(days=1)
    return out


def test_bars_before_a_hole_and_a_x10_jump_are_not_the_instruments(tmp_path):
    old = _daily(date(2019, 4, 1), 1.0, 40)              # another instrument under the symbol / token
    new = _daily(date(2022, 5, 10), 680.0, 30)           # the listing: x680 after a hole of about three years
    _own(tmp_path, "day", "RAINBOW", old + new)
    cache = Cache(tmp_path, load_config())
    got = cache.candles("day", "RAINBOW")
    assert got[0][0][:10] == "2022-05-10" and len(got) == 30
    dropped = cache.refused[("day", "RAINBOW")]
    assert dropped["before_listing"] == 40 and dropped["series_start"] == "2022-05-10"
    merged = [r for r in cr.symbol_rows(cache, "RAINBOW", ["day"], cr.Calendar()) if r["dataset"] == cr.MERGED][0]
    assert merged["before_listing"] == 40 and merged["series_start"] == "2022-05-10" and merged["jumps"] == []


def test_a_jump_without_a_hole_or_a_hole_without_a_jump_is_kept():
    a = _daily(date(2024, 1, 1), 100.0, 30)
    assert bt.listing_start(a + _daily(date(2024, 2, 12), 1500.0, 5), False) is None        # x15, no hole
    assert bt.listing_start(a + _daily(date(2024, 6, 3), 120.0, 5), False) is None          # hole, x1.2
    assert bt.listing_start(a + _daily(date(2024, 6, 3), 1500.0, 5), False) == "2024-06-03"
    assert bt.listing_start(a + _daily(date(2024, 6, 3), 1500.0, 5), True) is None          # never an index


def test_the_coverage_report_counts_invalid_bars_with_the_one_check():
    rows = five_minute(DAY, 3)
    rows.append([k(DAY, 9, 17), 100, 101, 99, 100, 1])    # not on the 5-minute grid: the old OHLC-only copy passed it
    s = cr.series_stats(rows, "5minute", False, cr.Calendar())
    assert s["invalid_bars"] == 1
