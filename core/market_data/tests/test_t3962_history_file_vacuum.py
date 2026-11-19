"""T-3962 (19 Nov 2026: the history cache file was 415 MB against its 256 MB bound).

Root cause: the bound counts the pieces' payload bytes (``DiskStore.bytes``); an evicted piece's pages stayed in the
file for good, because SQLite never shrinks a file on DELETE and the file had auto_vacuum NONE. Now a new file takes
auto_vacuum=INCREMENTAL and gives its free pages back after an eviction; a file made before is converted once, off
market, by a VACUUM when the disk has room. Synthetic pieces, fixed clocks, no network.
"""
from __future__ import annotations

import asyncio
import os
import random
import sqlite3
from datetime import date, datetime, timedelta

from market_data import history_days as hd
from market_data.options import IST

DAY = date(2026, 10, 1)


def _piece(seed: int, n: int = 400) -> hd.Piece:
    rnd = random.Random(seed)       # random prices so the compressed blobs have a real size (several pages each)
    candles = [[f"2026-10-01T09:{15 + i % 45:02d}:00+0530", rnd.random() * 1000, rnd.random() * 1000, rnd.random() * 1000,
                rnd.random() * 1000, rnd.randrange(10**6)] for i in range(n)]
    return hd.Piece(datetime(2026, 10, 1), datetime(2026, 10, 1, 23, 59, 59), datetime(2026, 10, 1, 23, 59, 59), 0.0, candles)


def _fill(store: hd.DiskStore, count: int) -> None:
    for k in range(count):
        store.save((str(k), "minute", 0), {DAY: _piece(k)})


def _clock():
    tick = {"t": 0.0}

    def clock():
        tick["t"] += 1.0
        return tick["t"]
    return clock


def _auto_vacuum(path) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA auto_vacuum").fetchone()[0]
    finally:
        conn.close()


def test_the_file_follows_the_bound_after_evictions(tmp_path):
    store = hd.DiskStore(tmp_path / "h.sqlite3", max_bytes=10**9, clock=_clock())
    _fill(store, 300)
    held = store.file_bytes()
    assert held > 1_000_000 and store.auto_vacuum == hd.INCREMENTAL_VACUUM and _auto_vacuum(store.path) == hd.INCREMENTAL_VACUUM
    store.max_bytes = 400_000                                # the bound is lowered (or a burst filled the store)
    store.save(("300", "minute", 0), {DAY: _piece(300)})     # one write: the eviction runs
    assert store.evicted > 100 and store.bytes <= 400_000
    # old code: the file kept every page it ever held (all 300 pieces, ~2x the bound and more)
    room = (hd.VACUUM_KEEP_PAGES + 64) * 4096            # the free pages kept for reuse, and the index and header pages
    assert store.file_bytes() <= 1.5 * 400_000 + room and store.file_bytes() < 0.3 * held, (held, store.file_bytes())
    assert store.vacuum_returned_pages > 0
    assert store.load(("300", "minute", 0), DAY, DAY)        # the newest piece is intact after the pages went back


def _old_file(path) -> hd.DiskStore:
    """A file made before this change: its tables created with auto_vacuum NONE, filled, then trimmed by hand."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(hd.DiskStore.SCHEMA)
    conn.commit()
    conn.close()
    store = hd.DiskStore(path, max_bytes=10**9, clock=_clock())
    _fill(store, 120)
    with store._connect() as conn:
        conn.execute("DELETE FROM history_days WHERE CAST(token AS INTEGER) < 100")
    store.bytes = None            # the next open reads the true sum
    store.auto_vacuum = None
    return store


def test_an_old_file_is_converted_once_off_market_and_keeps_its_pieces(tmp_path):
    store = _old_file(tmp_path / "h.sqlite3")
    big = store.file_bytes()
    out = store.convert_to_incremental(free_bytes=lambda _p: 10**12)
    assert out["state"] == "done" and _auto_vacuum(store.path) == hd.INCREMENTAL_VACUUM
    assert store.file_bytes() < 0.5 * big, (big, store.file_bytes())          # the 100 deleted pieces' pages are gone
    assert store.load(("110", "minute", 0), DAY, DAY) and not store.load(("5", "minute", 0), DAY, DAY)
    again = store.convert_to_incremental(free_bytes=lambda _p: 10**12)
    assert again["state"] == "not needed"                                     # once only


def test_the_conversion_is_skipped_with_its_reason_when_the_disk_is_short(tmp_path):
    store = _old_file(tmp_path / "h.sqlite3")
    big = store.file_bytes()
    out = store.convert_to_incremental(free_bytes=lambda _p: big)             # less than 3x the file
    assert out["state"] == "skipped" and "disk" in out["reason"]
    assert _auto_vacuum(store.path) == 0 and store.file_bytes() == big       # nothing was touched


def test_upkeep_waits_for_the_market_to_be_quiet(tmp_path):
    path = tmp_path / "h.sqlite3"
    _old_file(path)
    state = {"quiet": None}
    days = hd.HistoryDays(path, quiet=lambda _now: state["quiet"], now=lambda: datetime(2026, 10, 1, 11, 0, tzinfo=IST))
    asyncio.run(days.upkeep())                                                # in session: nothing runs
    assert _auto_vacuum(path) == 0
    state["quiet"] = datetime(2026, 10, 1, 15, 30)                            # after the close
    asyncio.run(days.upkeep())
    assert _auto_vacuum(path) == hd.INCREMENTAL_VACUUM and days.stats()["disk"]["vacuum"]["state"] in ("done", "skipped")
    assert days.stats()["disk"]["file_bytes"] == os.stat(path).st_size
