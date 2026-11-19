"""T-4199 (live 19 Nov 22:14-22:32, every market-data restart: the history store's ``_prepare`` held the writer thread
6-15 s and the first reads of the day, the index strip among them, waited 6-14 s for it). Reproduced on a copy of the
435 MB ``history_days.sqlite3`` with a cold page cache: 8.0 s, of which 9.8 s the join of the 2,676 batch flags with their
pieces' ``bytes`` (a column behind the candles blob, so every lookup walks overflow pages). The first load needs the
file ready and its total only; the batch flags' scan runs after it on the writer thread. SIMULATED file, a gate that
holds the batch scan open, no sleeps, no network."""
from __future__ import annotations

import asyncio
import threading
from contextlib import contextmanager
from datetime import date, datetime

from market_data import history_days as hd

FRI = date(2026, 11, 13)
BASE = ("7", "minute", 0)


class _Gated:
    """A pooled connection whose batch-join statement waits for the gate (what a cold disk does to it)."""

    def __init__(self, conn, gate: threading.Event, seen: list):
        self._conn, self._gate, self._seen = conn, gate, seen

    def execute(self, sql, *args):
        if "history_days_batch b JOIN" in sql:
            self._seen.append("batch join started")
            assert self._gate.wait(30), "the gate was never opened"
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _store(path, gate, seen):
    store = hd.DiskStore(path, max_bytes=10**9)
    real = store._connect

    @contextmanager
    def gated():
        with real() as conn:
            yield _Gated(conn, gate, seen)
    store._connect = gated
    return store


def _seed(path):
    """A file with one batch piece and one main piece, written by an ordinary store."""
    store = hd.DiskStore(path, max_bytes=10**9)
    piece = hd.Piece(datetime(2026, 11, 13, 9, 15), datetime(2026, 11, 13, 15, 29), datetime(2026, 11, 13, 16, 0), 1.0,
                     [["2026-11-13T09:15:00+0530", 1, 2, 0.5, 1.5, 10]])
    store.save(("7", "minute", 0), {FRI: piece}, batch=True)
    store.save(("8", "minute", 0), {FRI: piece}, batch=False)
    return store.batch_bytes


def test_the_first_read_after_a_restart_does_not_wait_for_the_batch_byte_scan(tmp_path):
    """Old code: ``_prepare`` ran the batch join before ``load_async`` could return, so a closed gate held the read."""
    path = tmp_path / "history_days.sqlite3"
    expected = _seed(path)
    assert expected > 0
    gate, seen = threading.Event(), []
    store = _store(path, gate, seen)

    async def run():
        loaded = await asyncio.wait_for(store.load_async(BASE, FRI, FRI), 10)   # the gate is still closed
        assert FRI in loaded and store.bytes is not None
        gate.set()
        await asyncio.get_running_loop().run_in_executor(None, lambda: store.pool.submit(lambda: None).result())
        return loaded
    asyncio.run(run())
    assert seen == ["batch join started"]                      # the scan still runs, once, behind the read
    assert store.batch_bytes == expected                       # and ends with the exact total


def test_a_write_queued_before_the_scan_keeps_the_batch_total_exact(tmp_path):
    """The scan and every write share the writer thread: a batch piece saved between the first read and the scan is in
    the file when the scan reads it, and is counted once."""
    path = tmp_path / "history_days.sqlite3"
    _seed(path)
    gate, seen = threading.Event(), []
    gate.set()
    store = _store(path, gate, seen)
    piece = hd.Piece(datetime(2026, 11, 13, 9, 15), datetime(2026, 11, 13, 15, 29), datetime(2026, 11, 13, 16, 0), 1.0,
                     [["2026-11-13T09:15:00+0530", 1, 2, 0.5, 1.5, 10]] * 5)

    async def run():
        await store.load_async(BASE, FRI, FRI)
        store.save_later(("9", "minute", 0), {FRI: piece}, batch=True)
        await asyncio.get_running_loop().run_in_executor(None, lambda: store.pool.submit(lambda: None).result())
    asyncio.run(run())
    with store._connect() as conn:
        exact = int(conn.execute(f"SELECT COALESCE(SUM(d.bytes), 0) FROM {store.BATCH_JOIN}").fetchone()[0])
    assert store.batch_bytes == exact
