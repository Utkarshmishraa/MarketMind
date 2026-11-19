"""T-4134: a stock's stored bars start at its latest recorded scheme-of-arrangement (demerger) ex-date.

The bars below are the store's own HEGAM bars around 7 Sep 2026 (volume backup of 18 Nov 2026), in a temporary data
root; no Kite, no clock. Old code: ``Cache.candles`` served 4 Sep (close 728.25) and 7 Sep (open 260) as one series,
so a PULLBACK position held over that weekend was stopped at the 260 open (-12.6 R) and every indicator read a 64 %
fall that was the graphite business leaving the share.
"""
from __future__ import annotations

import json
from datetime import date
from urllib.parse import urlsplit

from backtest.core import file_name, gate_store, load_config, scheme_days
from backtest.core.data import Cache
from backtest.tools import coverage_report as cr
from test_t2799_night_cache_validity import _own

EX_DATE = "2026-09-07"
DAY_BARS = [
    ["2026-09-01T00:00:00+0530", 732.4, 753.9, 721.1, 729.9, 3707105],
    ["2026-09-02T00:00:00+0530", 725, 726.3, 702.95, 706.4, 1020619],
    ["2026-09-03T00:00:00+0530", 709.9, 725.45, 699.9, 707.45, 1656554],
    ["2026-09-04T00:00:00+0530", 709, 744.9, 695.8, 728.25, 2565950],
    ["2026-09-07T00:00:00+0530", 260, 273, 250, 272.2, 3615221],
    ["2026-09-08T00:00:00+0530", 265.4, 265.4, 258.6, 258.6, 1334287],
    ["2026-09-09T00:00:00+0530", 257, 271.5, 255, 262.75, 3289030],
]
FIVE_MINUTE_BARS = [
    ["2026-09-04T15:10:00+0530", 731.1, 731.1, 724.25, 728.2, 99409],
    ["2026-09-04T15:15:00+0530", 728.2, 728.6, 726.5, 727, 36715],
    ["2026-09-04T15:20:00+0530", 726.55, 726.8, 723.2, 724.9, 82234],
    ["2026-09-04T15:25:00+0530", 724, 725.5, 721.95, 725.4, 118165],
    ["2026-09-07T09:15:00+0530", 479, 479, 479, 479, 0],
    ["2026-09-07T09:40:00+0530", 260, 260, 260, 260, 0],
    ["2026-09-07T09:55:00+0530", 260, 260, 260, 260, 0],
    ["2026-09-07T10:00:00+0530", 253.9, 273, 250, 262, 447914],
    ["2026-09-07T10:05:00+0530", 262, 264, 256.4, 257.75, 63750],
    ["2026-09-07T10:10:00+0530", 257.75, 264, 256.5, 264, 54430],
    ["2026-09-07T10:15:00+0530", 264, 268, 258, 258, 48480],
    ["2026-09-07T10:20:00+0530", 258, 265, 256, 264.9, 34913],
]
EXCHANGE_HOSTS = {"www.msei.in", "nsearchives.nseindia.com", "www.nseindia.com", "www.bseindia.com"}


def _store(root, symbol: str = "HEGAM") -> Cache:
    _own(root, "day", symbol, DAY_BARS)
    _own(root, "5minute", symbol, FIVE_MINUTE_BARS)
    return Cache(root, load_config())


def test_the_record_names_the_heg_demerger_with_an_exchange_circular_that_was_read():
    rows = scheme_days.load()["days"]["HEGAM"]
    assert [r["day"] for r in rows] == [EX_DATE]
    sources = rows[0]["sources"]
    for s in sources:
        assert urlsplit(s["url"]).hostname in EXCHANGE_HOSTS and s["title"] and s["read"]
        assert date.fromisoformat(s["date"]) <= date.fromisoformat(s["retrieved"])
    assert any(s["read"] == "the PDF itself" for s in sources)          # one circular opened and read, not a summary
    assert scheme_days.series_start("HEGAM") == EX_DATE
    assert scheme_days.series_start("RELIANCE") is None


def test_the_daily_series_starts_at_the_ex_date_and_the_report_says_why(tmp_path):
    cache = _store(tmp_path)
    got = cache.candles("day", "HEGAM")
    assert [r[0][:10] for r in got] == [EX_DATE, "2026-09-08", "2026-09-09"]
    assert got[0][1] == 260                                              # the stored prices themselves, no factor
    dropped = cache.refused[("day", "HEGAM")]
    assert dropped["before_listing"] == 4 and dropped["series_start"] == EX_DATE and dropped["scheme_day"] == EX_DATE
    merged = [r for r in cr.symbol_rows(cache, "HEGAM", ["day"], cr.Calendar()) if r["dataset"] == cr.MERGED][0]
    assert merged["scheme_day"] == EX_DATE and merged["before_listing"] == 4 and merged["jumps"] == []


def test_no_intraday_bar_of_the_company_before_the_scheme_is_read(tmp_path):
    cache = _store(tmp_path)
    got = cache.candles("5minute", "HEGAM")
    assert got and all(r[0][:10] == EX_DATE for r in got)
    assert got[0][0][11:16] == "09:40"                                   # the 479 print no later bar confirms is refused
    assert max(r[2] for r in got) <= 273                                 # nothing near the 725 of 4 Sep is left
    bars = cache.bars("5minute", "HEGAM")
    assert {b.session for b in bars} == {date(2026, 9, 7)}
    assert cache.refused[("5minute", "HEGAM")]["scheme_day"] == EX_DATE


def test_a_stock_without_a_recorded_day_keeps_the_same_bars(tmp_path):
    cache = _store(tmp_path, "OTHER")
    assert [r[0][:10] for r in cache.candles("day", "OTHER")][0] == "2026-09-01"
    assert ("day", "OTHER") not in cache.refused


def test_a_later_recorded_day_wins_and_an_index_is_never_cut(tmp_path):
    record = {"days": {"ABC": [{"day": "2019-02-04"}, {"day": "2024-07-11"}], "NIFTY 50": [{"day": "2024-07-11"}]}}
    assert scheme_days.series_start("ABC", record) == "2024-07-11"
    assert scheme_days.series_start("DEF", record) is None
    config = load_config()
    index = next(iter((config["fetch"].get("index_symbols") or {}).values()))
    _own(tmp_path, "day", file_name(index), DAY_BARS)
    real = scheme_days.RECORD
    try:
        scheme_days.load.cache_clear()
        scheme_days.RECORD = tmp_path / "record.json"
        scheme_days.RECORD.write_text(json.dumps({"days": {index: [{"day": EX_DATE}]}}), encoding="utf-8")
        assert len(Cache(tmp_path, config).candles("day", index)) == len(DAY_BARS)
    finally:
        scheme_days.RECORD = real
        scheme_days.load.cache_clear()


def test_the_record_and_its_reader_are_backtest_inputs():
    assert {"backtest/core/scheme_days.py", "config/stock_scheme_days.json"} <= set(gate_store.IMPLEMENTATION_FILES)
