"""T-3781 second part (owner 16 Nov 2026: fetch once, then append only what changed). Audit 17 Nov 2026
(local-data/reviews/2026-11-17-db-backend-audit.md section 4, offender 2: Sat 14 Nov one orchestrator minute series was
asked of Kite 54 times while a replay-lab backfill ran): the disk store's least-recently-used order never saw a read
served from memory, so the hot set aged on disk and a backfill evicted it first; and the batch tools' once-per-session
corporate-action re-read (``recheck``) of intraday bars was never held, so every later reader of those days asked Kite
again. SIMULATED Kite (a counting fake), fixed clocks, temp folders, no network, no sleeps. Each test fails on the code
before this change."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

from market_data import history_days as hd
from market_data.options import IST
from shared.contracts import history_gaps

EVENING = datetime(2026, 11, 16, 20, 0, tzinfo=IST)           # Mon 16 Nov, closed and settled
FRI = date(2026, 11, 13)
FRI_WINDOW = (datetime(2026, 11, 13), datetime(2026, 11, 13, 23, 59, 59))


def _days(tmp_path, max_disk_bytes=4_000):
    days = hd.HistoryDays(tmp_path / "history_days.sqlite3", max_disk_bytes=max_disk_bytes, now=lambda: EVENING,
                          wall=lambda: EVENING.timestamp())
    tick = {"t": 0.0}

    def clock():
        tick["t"] += 1.0
        return tick["t"]
    days.disk.clock = clock                                   # a strictly increasing disk clock (used_at order)
    return days


async def _flush(days) -> None:
    await asyncio.get_running_loop().run_in_executor(None, lambda: days.disk.pool.submit(lambda: None).result())


def _fetch(calls: list):
    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [["2026-11-13T09:15:00+0530", 1, 2, 0.5, 1.5, 10]]
    return fetch


def _on_disk(days, token) -> bool:
    return bool(days.disk.load((str(token), "minute", 0), FRI, FRI))


def test_a_piece_read_from_memory_stays_on_disk_while_older_ones_are_evicted(tmp_path):
    """Old code: only a disk load moved ``used_at``; the piece read again and again from memory aged like the piece
    read once, and the disk bound evicted both in save order."""
    calls: list = []

    async def run():
        days = _days(tmp_path)
        await days.get(1, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")   # read once
        await days.get(2, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")   # the hot one
        for token in range(3, 40):
            await days.get(token, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
            await days.get(2, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
        await _flush(days)
        return days
    days = asyncio.run(run())
    assert days.disk.evicted > 0 and days.disk.bytes <= days.disk.max_bytes
    assert len(calls) == 39                                    # token 2 served from memory every time
    assert _on_disk(days, 2)                                   # old code: evicted with token 1
    assert not _on_disk(days, 1)


def test_a_batch_backfill_evicts_its_own_pieces_never_the_main_set(tmp_path):
    """Old code: one least-recently-used order for everything: a backfill's pieces pushed the interactive ones out."""
    calls: list = []

    async def run():
        days = _days(tmp_path)
        await days.get(177665, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
        for token in range(10_000, 10_060):                    # the band backfill: many pieces read once
            await days.get(token, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")
        await _flush(days)
        return days
    days = asyncio.run(run())
    assert days.disk.evicted > 0
    assert _on_disk(days, 177665)                              # old code: evicted first (the oldest)
    assert days.disk.batch_bytes <= days.disk.batch_max
    assert days.stats()["disk"]["batch_bytes"] == days.disk.batch_bytes
    restarted = _days(tmp_path)                                # after a restart: read back from disk, no Kite call
    asyncio.run(restarted.get(177665, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles"))
    assert len(calls) == 61


def test_a_batch_piece_read_by_another_caller_joins_the_main_set_on_disk(tmp_path):
    calls: list = []

    async def run():
        days = _days(tmp_path, max_disk_bytes=1_000_000)
        await days.get(5, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        await _flush(days)
        held = days.disk.batch_bytes
        await days.get(5, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
        days._flush_touches()
        await _flush(days)
        return held, days.disk.batch_bytes
    held, after = asyncio.run(run())
    assert held > 0 and after == 0 and len(calls) == 1


def test_a_whole_day_corporate_action_reread_is_held_for_every_later_reader(tmp_path):
    """Old code: the fresh intraday bars of the re-read were never held: the backtest's and the archive's later reads
    of the same days asked Kite again."""
    calls: list = []

    async def run():
        days = _days(tmp_path, max_disk_bytes=1_000_000)
        candles, readjusted = await days.recheck(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")
        later = await days.get(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        again, _ = await days.recheck(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        return candles, readjusted, later, again
    candles, readjusted, later, again = asyncio.run(run())
    assert not readjusted and candles == later == again
    assert len(calls) == 1                                     # old code: 2 (the re-read was not held)


def test_whole_day_windows_of_different_spans_share_held_days_while_16_00_windows_do_not(tmp_path):
    """The audit's mechanism: two nightly overlap reads (Mon: 29 Oct-5 Nov, Tue: 30 Oct-6 Nov) share seven days."""
    whole, exact = [], []

    async def run():
        days = _days(tmp_path, max_disk_bytes=10_000_000)
        await days.get(8, "minute", *history_gaps.window(date(2026, 10, 29), date(2026, 11, 5)), False,
                       _fetch(whole), caller="replay-lab")
        await days.get(8, "minute", *history_gaps.window(date(2026, 10, 30), date(2026, 11, 6)), False,
                       _fetch(whole), caller="replay-lab")
        for first, last in ((date(2026, 10, 29), date(2026, 11, 5)), (date(2026, 10, 30), date(2026, 11, 6))):
            await days.get(9, "minute", datetime.combine(first, datetime.min.time()),
                           datetime.combine(last, datetime.min.time()).replace(hour=16), False, _fetch(exact),
                           caller="replay-lab")
    asyncio.run(run())
    assert len(whole) == 2 and whole[1][0] == datetime(2026, 11, 6)        # the second asks 6 Nov only
    assert len(exact) == 2 and exact[1][0] == datetime(2026, 10, 30)        # the old window: the whole span again
