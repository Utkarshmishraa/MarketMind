"""T-564: no synchronous SQLite on the Orchestrator event loop.

9 Oct 2026, 15:00-15:31 (after the T-530 fix): the loop froze 59 times for 30 s, each the SQLite busy wait of a
synchronous call on the loop thread while another connection held the lock. The watchdog named one call (14:04:
ideas/service.py _hot_symbols -> _prev_context -> store.daily_bars); a code read found the rest (review
docs/reviews/2026-10/postsession-2026-10-09/B-performance.md, finding 1).

Each test runs one path while another connection holds an EXCLUSIVE lock on the file for a few seconds (in WAL mode a
plain write lock does not stop readers; the exclusive lock stops reads and writes alike, which is what a checkpoint, a
WAL recovery or the 31-minute holder of 9 Oct did) and requires the loop to keep ticking: another coroutine's 20 ms
timer must fire on time. On the old code the loop stops for the whole hold. Every price and position is SIMULATED.
"""
from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

HOLD_SECONDS = 2.5
MAX_GAP_SECONDS = 1.0
UTC = timezone.utc


def hold_exclusive(path, seconds: float = HOLD_SECONDS) -> threading.Thread:
    """Another connection takes an EXCLUSIVE lock (locking_mode EXCLUSIVE: no reader or writer gets in) for ``seconds``."""
    ready = threading.Event()

    def run():
        conn = sqlite3.connect(str(path), timeout=30)
        conn.execute("PRAGMA locking_mode = EXCLUSIVE")
        conn.execute("BEGIN EXCLUSIVE")
        ready.set()
        time.sleep(seconds)
        conn.rollback()
        conn.close()

    thread = threading.Thread(target=run, name="t564-lock-holder", daemon=True)
    thread.start()
    assert ready.wait(5)
    return thread


async def max_loop_gap(work, db_path, hold: float = HOLD_SECONDS, must_wait: bool = True):
    """Run ``await work()`` while ``db_path`` is exclusively locked; return (largest heartbeat lateness, result)."""
    gaps: list[float] = []
    stop = False

    async def heartbeat():
        last = time.monotonic()
        while not stop:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            gaps.append(now - last - 0.02)
            last = now

    beat = asyncio.create_task(heartbeat())
    await asyncio.sleep(0.1)
    holder = hold_exclusive(db_path, hold)
    started = time.monotonic()
    try:
        result = await work()
    finally:
        waited = time.monotonic() - started
        stop = True
        await beat
        holder.join(10)
    if must_wait:
        assert waited >= hold * 0.7, "the path never waited for the lock: the test did not exercise contention"
    return max(gaps), result


# ------------------------------------------------------------------------------------------- ideas/service.py
def _service(tmp_path, monkeypatch, **kw):
    from orchestrator.ideas import service as service_module
    from orchestrator.tests.fake_kite import build_service
    service, kite, names = build_service(tmp_path, monkeypatch=monkeypatch, scale=400.0, **kw)
    return service, kite, names, service_module


def test_hot_symbols_prev_context_reads_never_freeze_the_loop(tmp_path, monkeypatch):
    """The 14:04 culprit: _hot_symbols -> _prev_context -> store.daily_bars, one synchronous read per symbol."""
    from orchestrator.tests.fake_kite import SESSION
    service, _, names, _ = _service(tmp_path, monkeypatch, symbols=8, watch=2)
    service.tuning = replace(service.tuning, quote_screen=False)
    targets = [("NIFTY 50", 256265, "NIFTY")] + [(n, i + 1, n) for i, n in enumerate(names)]
    gap, distances = asyncio.run(max_loop_gap(lambda: service._hot_symbols(SESSION, targets), service.store.database_path))
    assert gap < MAX_GAP_SECONDS, f"event loop stalled {gap:.1f} s in _hot_symbols / _prev_context"
    assert set(distances) == {t[0] for t in targets}
    assert all((s, SESSION) in service._prev and service._prev[(s, SESSION)] is not None for s, _, _ in targets)


def test_fast_pass_store_reads_never_freeze_the_loop(tmp_path, monkeypatch):
    """fast_pass: latest_scan, the F&O ban status (ban_list reads + DDL), the prev contexts and the index plan."""
    from orchestrator.ban_list import BanListStore
    from orchestrator.tests.fake_kite import SESSION, at_ist
    service, _, _, _ = _service(tmp_path, monkeypatch, symbols=10, watch=3)
    bans = BanListStore(service.store.database_path)
    bans.initialize()
    bans.set_ban_list([], SESSION, "MANUAL")
    service.ban_list = bans
    now = at_ist(SESSION, "11:00").astimezone(UTC)
    gap, _ = asyncio.run(max_loop_gap(lambda: service.fast_pass(now), service.store.database_path))
    assert gap < MAX_GAP_SECONDS, f"event loop stalled {gap:.1f} s in the fast pass"
    assert service.state["ban_list"]["loaded"] is True


def test_slow_pass_store_reads_never_freeze_the_loop(tmp_path, monkeypatch):
    """slow_pass: latest_scan, daily bars per equity symbol and per F&O underlying, the ban status."""
    from orchestrator.tests.fake_kite import SESSION, at_ist
    service, kite, _, _ = _service(tmp_path, monkeypatch, symbols=10, watch=4)
    now = at_ist(SESSION, "11:01").astimezone(UTC)
    gap, _ = asyncio.run(max_loop_gap(lambda: service.slow_pass(now), service.store.database_path))
    assert gap < MAX_GAP_SECONDS, f"event loop stalled {gap:.1f} s in the slow pass"
    assert kite.requests, "the pass ran (history was requested)"


def test_daily_refresh_store_calls_never_freeze_the_loop(tmp_path, monkeypatch):
    """refresh_daily (last_daily_session read, upsert_daily_bars write)."""
    from orchestrator.tests.fake_kite import SESSION
    service, _, names, _ = _service(tmp_path, monkeypatch, symbols=3, watch=1)
    tokens = {n: i + 1 for i, n in enumerate(names)}

    async def work():
        await service.refresh_daily(names, tokens, SESSION + timedelta(days=1))
        return await asyncio.to_thread(service.store.last_daily_session, names[0])

    gap, last = asyncio.run(max_loop_gap(work, service.store.database_path))
    assert gap < MAX_GAP_SECONDS, f"event loop stalled {gap:.1f} s in refresh_daily"
    assert last is not None
