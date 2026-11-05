"""T-2983: market-data reached 95-97 % of its 640 MB limit in the hour after the 16:00 after-close chain (3 Nov
502 -> 610 MB, 4 Nov 504 -> 623 MB, 5 Nov 207 -> 352 MB from a 15:47 restart). The chain's history jobs (tags
replay-lab, jobs, backtest) read thousands of (token, day) minute pieces once each, and every piece stayed in memory
until the 300,000-candle day-piece bound (~106 MB) was full. Old code: a synthetic after-close day of 120 tokens x 5
sessions of minute bars kept all 225,000 candles in memory. Now batch reads share a small pool of their own (still
stored on disk, read back without Kite); an interactive caller's pieces keep the main pool. SIMULATED Kite (a fake
fetch), fixed clock, no timing."""
from __future__ import annotations

import asyncio
import gc
import tracemalloc
from datetime import date, datetime, timedelta

from market_data import history_days as hd
from market_data.options import IST

NOW = datetime(2026, 11, 4, 16, 30, tzinfo=IST)          # after the close, the chain is running
SESSIONS = [date(2026, 10, 26) + timedelta(days=k) for k in range(5)]   # Mon 26 .. Fri 30 Oct


def _bars(day: date) -> list[list]:
    t, out = datetime(day.year, day.month, day.day, 9, 15), []
    while t < datetime(day.year, day.month, day.day, 15, 30):
        out.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), 100.0, 101.0, 99.0, 100.5, 10, 0])
        t += timedelta(minutes=1)
    return out                                            # 375 minute bars


def _cache(tmp_path):
    calls: list = []

    def fetch_for(token):
        async def fetch(start, end):
            calls.append((token, start.date()))
            return _bars(start.date())
        return fetch
    days = hd.HistoryDays(tmp_path / "history_days.sqlite3", wall=lambda: 0.0, now=lambda: NOW,
                          quiet=lambda now: None)
    return days, calls, fetch_for


def _read(days, fetch_for, token, day, caller):
    start = datetime(day.year, day.month, day.day, 9, 15)
    return asyncio.run(days.get(token, "minute", start, start.replace(hour=15, minute=29, second=30), False,
                                fetch_for(token), caller=caller))


def _after_close_chain(days, fetch_for, tokens=range(120)):
    for token in tokens:
        for day in SESSIONS:
            assert len(_read(days, fetch_for, token, day, "replay-lab")) == 375


def test_after_close_batch_reads_do_not_fill_memory(tmp_path):
    days, calls, fetch_for = _cache(tmp_path)
    gc.collect()
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    _after_close_chain(days, fetch_for)
    gc.collect()
    retained = tracemalloc.get_traced_memory()[0] - before
    tracemalloc.stop()
    stats = days.stats()
    assert len(calls) == 600                              # each piece read from Kite once
    # old code: 225,000 candles held (every piece); now at most the batch pool
    assert stats["candles"] <= stats["limits"]["max_batch_candles"] == hd.MAX_BATCH_MEMORY_CANDLES
    assert stats["batch_candles"] == stats["candles"] and stats["batch_evicted"] > 500
    assert retained < 25_000_000, retained                # measured: old code 55 MB retained in this run, now 5 MB


def test_an_evicted_batch_piece_is_read_back_from_disk_with_the_same_bars(tmp_path):
    days, calls, fetch_for = _cache(tmp_path)
    first = _read(days, fetch_for, 0, SESSIONS[0], "replay-lab")
    _after_close_chain(days, fetch_for, tokens=range(1, 60))
    asked = len(calls)
    assert _read(days, fetch_for, 0, SESSIONS[0], "replay-lab") == first
    assert _read(days, fetch_for, 0, SESSIONS[0], "orchestrator-candles") == first
    assert len(calls) == asked                            # from disk, no Kite call


def test_interactive_pieces_keep_the_main_pool_and_a_batch_piece_read_interactively_moves_there(tmp_path):
    days, calls, fetch_for = _cache(tmp_path)
    for token in range(30):                               # an in-session caller: 11,250 candles, all kept
        _read(days, fetch_for, 1000 + token, SESSIONS[-1], "orchestrator-candles")
    _read(days, fetch_for, 7, SESSIONS[-1], "replay-lab")
    _read(days, fetch_for, 7, SESSIONS[-1], "signal-engine")          # promoted: no longer counted as batch
    _after_close_chain(days, fetch_for, tokens=range(100, 200))
    stats = days.stats()
    assert stats["candles"] - stats["batch_candles"] == 31 * 375     # the 30 interactive pieces + the promoted one
    asked = len(calls)
    for token in range(30):
        _read(days, fetch_for, 1000 + token, SESSIONS[-1], "orchestrator-candles")
    _read(days, fetch_for, 7, SESSIONS[-1], "signal-engine")
    assert len(calls) == asked and days.stats()["disk_loads"] == 0   # served from memory
