"""T-530: the Orchestrator froze twice on 9 Oct 2026 (11:45-11:56, 12:56-12:58 IST; even GET /health hung).

Journal evidence: every `database is locked` arrived exactly 30 s apart (busy_timeout = 30000) and the tracebacks of
providers.ProviderManager._fetch_one -> Repository.set_provider_health and risk_budget_router.current_budget ->
capital_snapshot._put_first had no worker-thread frame: synchronous SQLite writes on the event-loop thread. While any
other writer held the lock, each of them stopped the whole loop for up to 30 s.

These tests hold the write lock from another connection (like the 9 Oct writer) and require the loop to keep ticking
while the write waits. On the old code the loop stops for the whole hold. The hold is a few seconds instead of 60 s
to keep the suite fast; the property is the same (the old code stalls for the full hold, whatever its length).
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
import time
from datetime import datetime, timezone

import httpx
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

HOLD_SECONDS = 3.0
MAX_GAP_SECONDS = 1.0


def _hold_write_lock(path, seconds: float) -> threading.Thread:
    ready = threading.Event()

    def run():
        conn = sqlite3.connect(path, timeout=30)
        conn.execute("BEGIN IMMEDIATE")
        ready.set()
        time.sleep(seconds)
        conn.rollback()
        conn.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(5)
    return thread


async def _max_loop_gap(work, db_path) -> tuple[float, object]:
    """Run ``work()`` while another connection holds the write lock; return (largest heartbeat gap, work result)."""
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
    holder = _hold_write_lock(db_path, HOLD_SECONDS)
    started = time.monotonic()
    result = await work()
    waited = time.monotonic() - started
    stop = True
    await beat
    holder.join(10)
    assert waited >= HOLD_SECONDS * 0.8, "the write did not wait for the lock: the test did not exercise contention"
    return max(gaps), result


def test_provider_refresh_writes_never_freeze_the_loop(tmp_path):
    from orchestrator.contracts import DataStatus, Source
    from orchestrator.market_client import ProviderError
    from orchestrator.providers import ProviderManager
    from orchestrator.storage import Repository
    from orchestrator.tests.test_runtime import make_settings

    settings = make_settings(tmp_path / "o.sqlite3")
    repo = Repository(settings.database_path)
    repo.initialize()

    async def main():
        manager = ProviderManager(settings, repo, httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))

        async def fetcher():
            raise ProviderError("Provider request timed out", DataStatus.DISCONNECTED)
        try:
            return await _max_loop_gap(lambda: manager._fetch_one(Source.ZERODHA, fetcher), settings.database_path)
        finally:
            await manager.market.close()

    gap, result = asyncio.run(main())
    assert result["status"] == DataStatus.DISCONNECTED.value
    assert gap < MAX_GAP_SECONDS, f"event loop stalled {gap:.1f} s while set_provider_health waited for the lock"
    with repo.connect() as conn:   # the write still landed once the lock was free
        row = conn.execute("SELECT status, last_error FROM provider_health WHERE source=?",
                           (Source.ZERODHA.value,)).fetchone()
    assert row["status"] == DataStatus.DISCONNECTED.value and row["last_error"] == "Provider request timed out"


def test_risk_budget_capital_snapshot_write_never_freezes_the_loop(tmp_path, monkeypatch):
    from market_contracts import risk_config
    from orchestrator import capital_snapshot, risk_budget as rb, risk_budget_router as rbr
    from orchestrator.storage import Repository
    from orchestrator.tests.test_risk_budget import CFG

    repo = Repository(tmp_path / "o.sqlite3")
    repo.initialize()
    capital_snapshot.bind(repo)
    capital_snapshot.reset_memory()
    monkeypatch.setattr(capital_snapshot, "preopen_start", lambda day: datetime(2000, 1, 1).time())
    monkeypatch.setattr(risk_config, "load_config", lambda path=None: {**CFG, "equity": {
        "source_url": "http://127.0.0.1:9/x", "collateral_in_opening_balance": "EXCLUDED"}})

    async def margins(cfg):
        return {"opening_balance": 100000.0, "live_balance": 90000.0, "collateral": 0.0,
                "fetched_at": "2026-10-09T09:05:00+05:30"}, None
    monkeypatch.setattr(rbr, "fetch_margins", margins)
    now = datetime(2026, 10, 9, 6, 15, tzinfo=timezone.utc)   # 11:45 IST, the first stall
    try:
        # T-948: the snapshot is written by the capital-snapshot worker's pass (snapshot_once), not by the read
        gap, stored = asyncio.run(_max_loop_gap(lambda: rbr.snapshot_once(now), repo.database_path))
        cfg, budget = asyncio.run(rbr.current_budget(now))
    finally:
        capital_snapshot.bind(None)
        capital_snapshot.reset_memory()
    assert gap < MAX_GAP_SECONDS, f"event loop stalled {gap:.1f} s while the capital snapshot waited for the lock"
    # T-882: the snapshot still stores the Kite base; there is no 1R any more
    assert stored is True
    assert budget["equity"] == 100000.0 and budget["one_r"] is None and budget["equity_source"] == "KITE_MARGINS"


# ------------------------------------------------------------------------------------------------ stall watchdog
def test_lag_monitor_logs_event_loop_lag_ms_when_the_loop_lags_over_threshold(caplog):
    from orchestrator import loop_watchdog

    async def main():
        task = asyncio.create_task(loop_watchdog.lag_monitor(threshold=0.2, interval=0.05))
        await asyncio.sleep(0.15)
        time.sleep(0.5)            # a synchronous call blocks the loop (what the 9 Oct writes did)
        await asyncio.sleep(0.15)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with caplog.at_level(logging.WARNING, logger="orchestrator.loop_watchdog"):
        asyncio.run(main())
    lags = [r for r in caplog.records if getattr(r, "log_event", None) == "event_loop_lag"]
    assert len(lags) == 1
    assert 400 <= lags[0].log_fields["event_loop_lag_ms"] < 2000


def test_lag_monitor_is_silent_on_a_healthy_loop(caplog):
    from orchestrator import loop_watchdog

    async def main():
        task = asyncio.create_task(loop_watchdog.lag_monitor(threshold=0.5, interval=0.02))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with caplog.at_level(logging.WARNING, logger="orchestrator.loop_watchdog"):
        asyncio.run(main())
    assert not [r for r in caplog.records if getattr(r, "log_event", None)]


def test_stall_sentinel_names_the_blocking_call_while_the_stall_is_going_on(caplog):
    from orchestrator import loop_watchdog
    sentinel = loop_watchdog.StallSentinel(threshold=0.2, check_every=0.05)

    release = threading.Event()

    def lock_holder_in_worker_thread():
        release.wait(5)

    def blocking_sqlite_write_on_the_loop():
        time.sleep(0.8)

    async def main():
        sentinel.start()
        holder = threading.Thread(target=lock_holder_in_worker_thread, name="holder", daemon=True)
        holder.start()
        monitor = asyncio.create_task(loop_watchdog.lag_monitor(threshold=0.2, interval=0.05, sentinel=sentinel))
        await asyncio.sleep(0.15)
        blocking_sqlite_write_on_the_loop()
        await asyncio.sleep(0.15)
        monitor.cancel()
        with pytest.raises(asyncio.CancelledError):
            await monitor
        sentinel.stop()
        release.set()
        holder.join(5)

    with caplog.at_level(logging.WARNING, logger="orchestrator.loop_watchdog"):
        asyncio.run(main())
    blocked = [r for r in caplog.records if getattr(r, "log_event", None) == "event_loop_blocked"]
    assert len(blocked) == 1, "one record per stall, logged while the loop was still blocked"
    assert "blocking_sqlite_write_on_the_loop" in blocked[0].log_fields["stack"]
    assert blocked[0].log_fields["event_loop_lag_ms"] >= 200
    assert "lock_holder_in_worker_thread" in blocked[0].log_fields["other_threads"]["holder"]
    assert [r for r in caplog.records if getattr(r, "log_event", None) == "event_loop_unblocked"]


def test_orchestrator_lifespan_supervises_the_loop_watchdog(tmp_path, monkeypatch):
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.market_client import MarketClient
    from orchestrator.storage import Repository
    from orchestrator.tests.test_runtime import make_settings
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url="http://127.0.0.1:9")
    repo = Repository(settings.database_path)
    market = MarketClient(settings, httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    app = create_app(settings, repo, market=market)
    with TestClient(app) as client:
        client.get("/health")
        states = app.state.supervisor.states()
        names = {t.name for t in threading.enumerate()}
    assert "loop-stall-sentinel" in names
    assert states["loop_watchdog"]["state"] == "running" and states["loop_watchdog"]["required"] is False
