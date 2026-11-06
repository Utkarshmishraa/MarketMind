"""T-3019 (live 5 Nov: market-data reads p95 1217 ms over the whole day; historical the busiest route, 27,286 reads, p95
801 ms): every read and write of the history day-piece store ran on ONE worker thread, a read that fetched from Kite
waited there for its own save, and a disk load also wrote (``used_at``), so loads queued behind every pending save.

Now writes stay on one writer thread per file, in order, and no read waits for them; loads run on a reader thread and
wait only for the writes already submitted for their own instrument. The writer thread is held by the test (a busy
writer: after a restart, the after-close batch); the old code never finished these reads while it was held.
SIMULATED Kite (synthetic bars), fixed IST clock, no network, no orders."""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime

from market_data import history_days as hd
from market_data.tests.test_t1520_history_days import NOW, synthetic_bars, until

INTERVAL = "5minute"
WINDOW = (datetime(2026, 10, 21, 9, 15), datetime(2026, 10, 22, 15, 29, 59))
WIDER = (datetime(2026, 10, 20, 9, 15), datetime(2026, 10, 22, 15, 29, 59))


def _days(path) -> hd.HistoryDays:
    return hd.HistoryDays(path, now=lambda: NOW)


async def _kite(start, end):
    return synthetic_bars(INTERVAL, start, end)


async def _no_kite(start, end):
    raise AssertionError(f"Kite asked for {start} .. {end}: the bars were held")


def _drain(days: hd.HistoryDays) -> None:
    """Every write submitted so far to the store's writer thread is done."""
    days.disk.pool.submit(lambda: None).result()


def test_a_read_neither_waits_for_its_save_nor_queues_its_disk_load_behind_writes(tmp_path):
    path = tmp_path / "history_days.sqlite3"
    days = _days(path)
    gate = threading.Event()

    async def run():
        first = await days.get(5, INTERVAL, *WINDOW, False, _kite)
        _drain(days)
        days.disk.pool.submit(gate.wait)                     # the writer is busy (saves of other instruments)
        try:
            # 20 Oct is looked up on disk (a load) and then fetched (a save): before, both queued behind the writer
            wider = asyncio.ensure_future(days.get(5, INTERVAL, *WIDER, False, _kite))
            await until(wider.done)                          # old code: never done while the writer was held
            other = asyncio.ensure_future(days.get(6, INTERVAL, *WINDOW, False, _kite))   # another instrument
            await until(other.done)
        finally:
            gate.set()
        return first, wider.result(), other.result()

    first, wider, other = asyncio.run(run())
    assert wider[-len(first):] == first and len(wider) == len(first) * 3 // 2 and other == first
    _drain(days)
    again = asyncio.run(_days(path).get(5, INTERVAL, *WIDER, False, _no_kite))   # a restart: every day from disk
    assert again == wider
    assert days.stats()["disk_errors"] == 0


def test_a_load_waits_for_the_pending_write_of_its_own_instrument(tmp_path):
    """A process that reads an instrument whose save is still queued reads it after that save (the newest bars), so a
    held day is never asked of Kite again; a load of the store is a pure read (the use is written afterwards)."""
    path = tmp_path / "history_days.sqlite3"
    writer, reader = _days(path), _days(path)
    gate = threading.Event()

    async def run():
        for days in (writer, reader):                        # both processes have opened the store
            await days.disk.run(days.disk.holds_token, "0")
        writer.disk.pool.submit(gate.wait)                   # the writer thread is held from here on
        try:
            read = asyncio.ensure_future(writer.get(7, INTERVAL, *WINDOW, False, _kite))
            await until(read.done)                           # answered; its save is queued (old code: never done)
            fetched = read.result()
            held = asyncio.ensure_future(reader.get(7, INTERVAL, *WINDOW, False, _no_kite))
            for _ in range(50):
                await asyncio.sleep(0)
            waiting = not held.done()                        # its load waits for the queued save of token 7
        finally:
            gate.set()
        return fetched, waiting, await held

    fetched, waiting, held = asyncio.run(run())
    assert waiting and held == fetched
    assert reader.stats()["disk_loads"] == 2 and reader.stats()["upstream_calls"] == 0
