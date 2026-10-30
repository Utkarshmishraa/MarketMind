"""T-250 WS-A / ADR-2: supervised workers and honest /health readiness."""
from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.market_client import MarketClient
from orchestrator.storage import Repository
from market_observability.supervisor import Supervisor, SupervisorConfig
from orchestrator import clock as clk
from orchestrator.tests.test_runtime import make_settings


def _fast(delay=0.0, **kw):
    async def no_wait(_):
        await asyncio.sleep(delay)
    return Supervisor(config=SupervisorConfig(backoff_initial=0.01, backoff_max=0.04, failed_after=3,
                                              healthy_after=60), sleep=no_wait, clock=clk, **kw)


def test_exception_is_logged_recorded_and_the_worker_restarts():
    async def run():
        incidents = []
        sv = _fast(record=lambda e, d: incidents.append((e, d)))
        attempts = []

        async def worker():
            attempts.append(1)
            if len(attempts) < 3:
                raise RuntimeError("sqlite3.OperationalError: disk I/O error")
            await asyncio.sleep(30)

        sv.spawn("w", worker)
        for _ in range(200):
            await asyncio.sleep(0.01)
            if len(attempts) >= 3:
                break
        state = sv.states()["w"]
        assert len(attempts) == 3 and state["state"] == "running" and state["restarts"] == 2
        # T-1002: the first spawn announces the supervisor (clears incidents of an earlier process); two crashes
        # stay below the failure-streak threshold, so no worker_failing incident.
        assert [e for e, _ in incidents] == ["supervisor_started", "worker_failed", "worker_failed"]
        assert "RuntimeError" in incidents[1][1]["traceback"] and incidents[1][1]["worker"] == "w"
        assert "disk I/O" in state["last_error"]
        await sv.stop()
        assert sv.states()["w"]["state"] == "stopped"
    asyncio.run(run())


def test_repeated_failures_flip_to_failed_and_make_the_service_not_ready_then_it_heals():
    async def run():
        sv = _fast(delay=0.05)
        runs = []

        async def worker():
            runs.append(1)
            if len(runs) <= 4:
                raise ValueError("boom")
            await asyncio.sleep(30)

        sv.spawn("w", worker)
        seen_failed = False
        for _ in range(300):
            await asyncio.sleep(0.005)
            if sv.states()["w"]["state"] == "failed":
                seen_failed = True
                ok, bad = sv.ready()
                assert not ok and bad == ["w"]
                break
        assert seen_failed
        for _ in range(300):
            await asyncio.sleep(0.01)
            if sv.states()["w"]["state"] == "running":
                break
        assert sv.states()["w"]["state"] == "running" and sv.ready()[0]
        await sv.stop()
    asyncio.run(run())


def test_a_killed_worker_task_is_restarted_not_forgotten():
    async def run():
        sv = _fast()

        async def worker():
            await asyncio.sleep(30)

        task = sv.spawn("w", worker)
        await asyncio.sleep(0.02)
        inner = [t for t in asyncio.all_tasks() if t is not task and not t.done() and t is not asyncio.current_task()]
        task.cancel()                      # killed from outside, not by stop()
        await asyncio.sleep(0.05)
        assert sv.states()["w"]["restarts"] >= 1 and "cancelled" in sv.states()["w"]["last_error"]
        await sv.stop()
        assert inner is not None
    asyncio.run(run())


def test_silent_worker_becomes_stale_and_optional_workers_do_not_gate_readiness():
    async def run():
        sv = _fast()

        async def quiet():
            await asyncio.sleep(30)

        sv.spawn("needs_beat", quiet, max_silence=0.05)
        sv.spawn("optional", quiet, required=False, max_silence=0.05)
        await asyncio.sleep(0.15)
        states = sv.states()
        assert states["needs_beat"]["state"] == "stale" and states["optional"]["state"] == "stale"
        assert sv.ready() == (False, ["needs_beat"])
        sv.beat("needs_beat")
        assert sv.states()["needs_beat"]["state"] == "running"
        await sv.stop()
    asyncio.run(run())


def test_a_failing_incident_sink_never_stops_supervision():
    async def run():
        def bad_sink(*_):
            raise OSError("sink down")
        sv = _fast(record=bad_sink)
        count = []

        async def worker():
            count.append(1)
            if len(count) < 2:
                raise RuntimeError("x")
            await asyncio.sleep(30)
        sv.spawn("w", worker)
        await asyncio.sleep(0.1)
        assert len(count) == 2
        await sv.stop()
    asyncio.run(run())


# ---- /health through the real app ------------------------------------------------------------------------
@pytest.fixture
def build_app(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")

    def build():
        settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url="http://127.0.0.1:9")
        repo = Repository(settings.database_path)
        market = MarketClient(settings, httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
        return create_app(settings, repo, market=market), repo
    return build


def test_health_keeps_its_keys_and_adds_ready_and_worker_states(build_app):
    app, _ = build_app()
    with TestClient(app) as client:
        response = client.get("/health")
        body = response.json()
    assert response.status_code == 200
    for key in ("platform", "required", "orchestrator", "server", "tracker", "zerodha", "last_market_update", "as_of"):
        assert key in body
    assert body["ready"] is True and body["orchestrator"] == "healthy"
    assert body["workers"]["deliver_equity_handoffs"]["state"] == "running"   # T-2122: deliver_outbox is deleted
    assert body["workers"]["nifty_context"]["state"] == "running"   # T-2144: the retired decision_scheduler's place
    assert "disabled" in body["nifty_context"]["idle_reason"]       # conftest disables it for unit tests


def test_health_reports_a_failed_required_worker_with_http_200(build_app, monkeypatch):
    monkeypatch.setenv("WORKER_FAILED_AFTER", "1")
    monkeypatch.setenv("WORKER_BACKOFF_INITIAL_SECONDS", "30")
    app, _ = build_app()
    with TestClient(app) as client:
        loop_task = app.state.supervisor.workers["lapse_sweeper"].task
        loop_task.get_loop().call_soon_threadsafe(loop_task.cancel)
        deadline = time.time() + 5
        body = {}
        while time.time() < deadline:
            response = client.get("/health")
            body = response.json()
            if not body["ready"]:
                break
            time.sleep(0.05)
    assert response.status_code == 200
    assert body["ready"] is False and body["orchestrator"] == "degraded" and body["platform"] == "degraded"
    assert body["ready_detail"]["failed_workers"] == ["lapse_sweeper"]
    assert body["workers"]["lapse_sweeper"]["state"] == "failed" and body["workers"]["lapse_sweeper"]["restarts"] == 1


def test_health_is_degraded_when_the_database_is_not_writable(build_app, monkeypatch):
    app, repo = build_app()
    monkeypatch.setattr(repo, "readable", lambda timeout=0.5: (False, "OperationalError: unable to open database file"))
    with TestClient(app) as client:
        body = client.get("/health").json()
    assert body["ready"] is False and body["ready_detail"]["database_writable"] is False
    assert body["platform"] == "degraded"


def test_repository_writable_probe_is_true_on_a_good_database_and_false_when_locked(tmp_path):
    repo = Repository(tmp_path / "w.sqlite3")
    repo.initialize()
    assert repo.writable()[0] is True
    import sqlite3
    blocker = sqlite3.connect(repo.database_path, timeout=1)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        ok, error = repo.writable(timeout=0.2)
    finally:
        blocker.rollback()
        blocker.close()
    assert ok is False and "locked" in error
