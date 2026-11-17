"""T-2073: the chain's backtest fetch records its session's day bars as provisional, so the next night's chain re-reads
them. INDIA VIX closed 22 Oct at 15.73 in the evening and 15.76 at 01:30 (docs/designs/backtest-data-freshness.md); no
Kite or NSE document says when a day close settles, so the evening's day bar is re-read once instead of trusted.

Before (after T-2071 retired the evening tail): a 16:30 chain fetch recorded day coverage to the clock, the next night
fetched forward from there and the evening's day bar was never replaced.

Fixture data only (SIMULATED candles in a temporary data root, a fake market-data); no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from argparse import Namespace
from datetime import date, datetime, timedelta

from shared.contracts import batch_result as job_result
from shared.contracts.kite_history import READJUST_OVERLAP_DAYS
from backtest.core import cli
from backtest.core import data as bt_data
from backtest.tests.test_t1740_coverage_finality import FRI, Market, _config, _fetch, _root, ist

MON = date(2026, 10, 26)


def test_the_sessions_day_bars_are_recorded_only_to_its_open():
    assert bt_data.coverage_end(ist(FRI, 16, 30), "day", FRI) == ist(FRI, 9, 15)
    assert bt_data.coverage_end(ist(FRI, 16, 30), "day") == ist(FRI, 16, 30)            # a manual fetch: the clock
    assert bt_data.coverage_end(ist(FRI, 16, 30), "5minute", FRI) == ist(FRI, 16, 30)   # intraday: final at 15:45
    # before the day bars are final the not-final rule already holds the session open
    assert bt_data.coverage_end(ist(FRI, 15, 50), "day", FRI) == ist(FRI, 9, 15)


def test_the_next_nights_chain_re_reads_the_evening_day_bar(tmp_path, monkeypatch):
    # this fixture answers one candle per window, so its store is all holes; T-3806's hole re-ask has its own tests
    monkeypatch.setattr(bt_data, "day_holes", lambda directory, meta, state, now: ([], {}))
    root, cache = _root(tmp_path)
    evening = Market()
    result = _fetch(root, ist(FRI, 16, 30), evening)                                   # session=FRI (the chain)
    assert result["status"] == "COMPLETE"
    assert cache.candles("day", "AAA")[-1][0].startswith(FRI.isoformat())            # the bar is on disk tonight
    assert datetime.fromisoformat(cache.own_meta("day", "AAA")["to"]) == ist(FRI, 9, 15)
    night = Market()
    asyncio.run(bt_data.fetch(_config(), root, now=lambda: ist(MON, 16, 30), client_factory=lambda: night,
                              session=MON.isoformat()))
    aaa = [(a, b) for t, a, b in night.windows if t == "10"]
    # Fri read again; T-2798: the same request re-reads READJUST_OVERLAP_DAYS of stored sessions before it (a stock)
    overlap_from = FRI - timedelta(days=READJUST_OVERLAP_DAYS)
    assert aaa == [(ist(overlap_from, 0, 0), ist(MON, 23, 59) + timedelta(seconds=59))]   # whole days (16 Nov 2026)
    assert datetime.fromisoformat(cache.own_meta("day", "AAA")["to"]) == ist(MON, 9, 15)


def test_the_result_measures_the_backlog_as_of_the_provisional_open(tmp_path, monkeypatch):
    """T-2059 lesson kept: measured at the clock, every series covered to the session's open looked incomplete."""
    root, _ = _root(tmp_path)
    summary = _fetch(root, ist(FRI, 16, 30), Market())
    out = tmp_path / "result.json"
    monkeypatch.setenv(job_result.ENV, str(out))
    monkeypatch.setattr(cli, "_root", lambda config: root)
    args = Namespace(session=FRI.isoformat(), symbols=None, only=None, budget_minutes=None)
    assert cli._report_fetch(summary, _config(), args) == 0
    detail = job_result.read(out)["detail"]
    assert "2026-10-23 day bars provisional" in detail and "of 3 series complete" in detail
    assert summary["progress"]["series_complete"] >= 1                                # AAA, covered to Fri's open
