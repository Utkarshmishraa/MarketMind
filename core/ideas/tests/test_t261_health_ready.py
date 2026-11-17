"""T-261: /health/live and /health/ready on the Orchestrator, heartbeats for every supervised loop, and the
T-260 decision-scheduler cadence fault (gap > interval + tolerance in session is recorded, never a restart)."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.market_client import MarketClient
from ideas.storage import Repository
from shared.observability.supervisor import Supervisor, SupervisorConfig
from ideas import clock as clk
from ideas.tests.test_runtime import make_settings

IST = timezone(timedelta(hours=5, minutes=30))
MONDAY_ACTIVE = datetime(2026, 10, 5, 11, 0, tzinfo=IST)   # Mon 5 Oct 2026 11:00 IST, a trading day


@pytest.fixture
def build_app(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")

    def build(**overrides):
        settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url="http://127.0.0.1:9", **overrides)
        repo = Repository(settings.database_path)
        market = MarketClient(settings, httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
        return create_app(settings, repo, market=market), repo
    return build


def test_a_stale_heartbeat_makes_ready_503_naming_the_loop_while_live_stays_200(build_app):
    app, _ = build_app()
    with TestClient(app) as client:
        sv = app.state.supervisor
        real_beat = sv.beat
        sv.beat = lambda name: None if name == "lapse_sweeper" else real_beat(name)   # the loop "hangs"
        sv.workers["lapse_sweeper"].last_beat = time.monotonic() - 10_000
        ready = client.get("/health/ready")
        live = client.get("/health/live")
        health = client.get("/health").json()
    assert ready.status_code == 503
    body = ready.json()
    assert body["ready"] is False and body["failing_workers"] == ["lapse_sweeper"]
    assert body["failing"][0]["state"] == "stale" and body["failing"][0]["seconds_since_heartbeat"] > 300
    assert live.status_code == 200
    assert health["ready"] is False and health["ready_detail"]["failed_workers"] == ["lapse_sweeper"]


def test_t585_health_is_also_served_under_the_proxied_prefix(build_app):
    """The desk page behind the client (the published web port) can reach only /api/ideas/*; its health bar reads this."""
    app, _ = build_app()
    with TestClient(app) as client:
        plain, proxied = client.get("/health"), client.get("/api/ideas/health")
    assert proxied.status_code == plain.status_code == 200
    assert set(proxied.json()) == set(plain.json()) and "ready" in proxied.json()


def test_ready_is_503_when_the_database_does_not_answer(build_app, monkeypatch):
    app, repo = build_app()
    monkeypatch.setattr(repo, "readable", lambda timeout=0.5: (False, "OperationalError: unable to open database file"))
    with TestClient(app) as client:
        ready = client.get("/health/ready")
    assert ready.status_code == 503 and ready.json()["database_readable"] is False
    assert "unable to open" in ready.json()["database_error"]


async def _spawn(sv, factory):
    sv.spawn("sqlite_probe", factory, max_silence=180)


def test_injected_sqlite_error_restarts_the_loop_and_stores_a_traceback(build_app, monkeypatch):
    monkeypatch.setenv("WORKER_BACKOFF_INITIAL_SECONDS", "0.01")
    calls = {"n": 0}

    async def flaky():   # T-2784: a supervised store loop of the app (the retired equity hand-off loop was the example)
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database disk image is malformed")
        while True:
            await app.state.supervisor.nap("sqlite_probe", 1)
    app, repo = build_app()
    from shared.observability.client import TelemetryClient
    emitted = []
    monkeypatch.setattr(TelemetryClient, "emit", lambda self, event, **data: emitted.append((event, data)))
    with TestClient(app) as client:
        sv = app.state.supervisor
        client.portal.call(lambda: _spawn(sv, flaky))
        deadline = time.time() + 5
        while time.time() < deadline and not (calls["n"] >= 2 and any(e == "worker_failed" for e, _ in emitted)):
            time.sleep(0.05)
        state = sv.states()["sqlite_probe"]
        ready = client.get("/health/ready")
    assert calls["n"] >= 2, "the loop was not restarted"
    assert state["restarts"] >= 1 and "OperationalError" in state["last_error"]
    incidents = [(e, d) for e, d in emitted if e == "worker_failed"]   # the Operations incident (telemetry)
    event, data = incidents[0]
    assert event == "worker_failed" and data["worker"] == "sqlite_probe"
    assert "Traceback" in data["traceback"] and "database disk image is malformed" in data["traceback"]
    assert ready.status_code == 200    # one restart is recovery, not "not ready"


def test_nap_beats_while_it_waits():
    async def run():
        sv = Supervisor(config=SupervisorConfig(), clock=clk)
        beats = []
        sv.beat = lambda name: beats.append(name)

        async def fast(_):
            await asyncio.sleep(0)
        sv._nap_sleep = fast
        await sv.nap("w", 95, chunk=30)
        return beats
    beats = asyncio.run(run())
    assert beats == ["w"] * 5     # before, then after each of the 30/30/30/5 s chunks


# ---- T-260: cadence gap is a recorded fault ------------------------------------------------------------------------


# ---- T-261 (8 Oct live FAIL follow-up): readiness names the failed check -------------------------------------------

def test_ready_names_each_check_and_the_failed_one(build_app, monkeypatch):
    app, repo = build_app()
    with TestClient(app) as client:
        ok = client.get("/health/ready").json()
        monkeypatch.setattr(repo, "readable", lambda timeout=0.5: (False, "OperationalError: database is locked"))
        bad = client.get("/health/ready")
    # T-2198: `warm` (the start-up warm of the Desk's reads; switched off in unit tests, so ready at once); T-3867: `sources` (market data and the
    # broker answer before the first passes; the wait is off in unit tests, so ready at once)
    assert ok["checks"] == {"workers": True, "database": True, "config": True, "warm": True, "sources": True}
    assert ok["failed_checks"] == []
    assert bad.status_code == 503 and bad.json()["failed_checks"] == ["database"]


def test_ready_is_503_when_the_config_is_not_usable(build_app, monkeypatch):
    import ideas.api as api_mod
    app, _ = build_app()
    monkeypatch.setattr(api_mod, "_config_check", lambda settings: (False, "database_path is not set"))
    with TestClient(app) as client:
        ready = client.get("/health/ready")
        live = client.get("/health/live")
    assert ready.status_code == 503 and ready.json()["failed_checks"] == ["config"]
    assert "database_path" in ready.json()["config_error"] and live.status_code == 200


def test_config_check_rejects_a_missing_path(tmp_path):
    from ideas.api import _config_check
    settings = make_settings(tmp_path / "o.sqlite3")
    assert _config_check(settings) == (True, None)
    assert _config_check(None)[0] is False
    assert _config_check(replace(settings, database_path=""))[0] is False


def test_live_does_no_io(build_app, monkeypatch):
    app, repo = build_app()
    with TestClient(app) as client:
        def boom(*a, **k):
            raise AssertionError("/health/live must not touch the database")
        monkeypatch.setattr(repo, "readable", boom)
        monkeypatch.setattr(app.state.supervisor, "readiness", boom)
        assert client.get("/health/live").status_code == 200
