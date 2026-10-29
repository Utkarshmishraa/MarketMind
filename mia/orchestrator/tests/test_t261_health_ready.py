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

from orchestrator.api import create_app
from orchestrator.decision_scheduler import CycleRunner, DecisionScheduler
from orchestrator.market_client import MarketClient
from orchestrator.session import MarketSessionEngine
from orchestrator.storage import Repository
from market_observability.supervisor import Supervisor, SupervisorConfig
from orchestrator import clock as clk
from orchestrator.tests.test_runtime import make_settings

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


def test_live_is_always_200_and_ready_is_200_with_every_required_loop_beating(build_app):
    app, _ = build_app()
    with TestClient(app) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")
    assert live.status_code == 200 and live.json()["status"] == "live"
    assert ready.status_code == 200, ready.json()
    body = ready.json()
    assert body["ready"] is True and body["failing_workers"] == [] and body["database_readable"] is True
    for loop in ("deliver_equity_handoffs", "lapse_sweeper", "decision_scheduler"):
        assert loop in body["required_workers"]
    # T-2122: the NIFTY decision outbox and tracker hand-off loops are deleted (nothing ever filled them)
    assert not {"deliver_outbox", "deliver_handoffs"} & set(body["required_workers"])
    # every required loop now declares a heartbeat (the ideas worker is disabled in unit tests)
    assert body["workers_without_heartbeat"] == []
    assert body["scheduler_gap_faults"] == 0


def test_every_supervised_loop_has_a_heartbeat_limit(build_app):
    app, _ = build_app()
    with TestClient(app):
        states = app.state.supervisor.states()
    for name in ("deliver_equity_handoffs", "lapse_sweeper", "decision_scheduler"):
        assert states[name]["max_silence"], name


def test_a_stale_heartbeat_makes_ready_503_naming_the_loop_while_live_stays_200(build_app):
    app, _ = build_app()
    with TestClient(app) as client:
        sv = app.state.supervisor
        real_beat = sv.beat
        sv.beat = lambda name: None if name == "deliver_equity_handoffs" else real_beat(name)   # the loop "hangs"
        sv.workers["deliver_equity_handoffs"].last_beat = time.monotonic() - 10_000
        ready = client.get("/health/ready")
        live = client.get("/health/live")
        health = client.get("/health").json()
    assert ready.status_code == 503
    body = ready.json()
    assert body["ready"] is False and body["failing_workers"] == ["deliver_equity_handoffs"]
    assert body["failing"][0]["state"] == "stale" and body["failing"][0]["seconds_since_heartbeat"] > 180
    assert live.status_code == 200
    assert health["ready"] is False and health["ready_detail"]["failed_workers"] == ["deliver_equity_handoffs"]


def test_t585_health_is_also_served_under_the_proxied_prefix(build_app):
    """The desk page behind the client (the published web port) can reach only /api/orchestrator/*; its health bar reads this."""
    app, _ = build_app()
    with TestClient(app) as client:
        plain, proxied = client.get("/health"), client.get("/api/orchestrator/health")
    assert proxied.status_code == plain.status_code == 200
    assert set(proxied.json()) == set(plain.json()) and "ready" in proxied.json()


def test_ready_is_503_when_the_database_does_not_answer(build_app, monkeypatch):
    app, repo = build_app()
    monkeypatch.setattr(repo, "readable", lambda timeout=0.5: (False, "OperationalError: unable to open database file"))
    with TestClient(app) as client:
        ready = client.get("/health/ready")
    assert ready.status_code == 503 and ready.json()["database_readable"] is False
    assert "unable to open" in ready.json()["database_error"]


def test_injected_sqlite_error_restarts_the_loop_and_stores_a_traceback(build_app, monkeypatch):
    monkeypatch.setenv("WORKER_BACKOFF_INITIAL_SECONDS", "0.01")
    from orchestrator.ideas.store import IdeaStore
    calls = {"n": 0}
    real = IdeaStore.pending_equity_handoffs

    def flaky(self):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database disk image is malformed")
        return real(self)
    monkeypatch.setattr(IdeaStore, "pending_equity_handoffs", flaky)
    app, repo = build_app(trade_tracker_url="http://127.0.0.1:9")
    from market_observability.client import TelemetryClient
    emitted = []
    monkeypatch.setattr(TelemetryClient, "emit", lambda self, event, **data: emitted.append((event, data)))
    with TestClient(app) as client:
        sv = app.state.supervisor
        deadline = time.time() + 5
        while time.time() < deadline and not (calls["n"] >= 2 and any(e == "worker_failed" for e, _ in emitted)):
            time.sleep(0.05)
        state = sv.states()["deliver_equity_handoffs"]
        ready = client.get("/health/ready")
    assert calls["n"] >= 2, "the loop was not restarted"
    assert state["restarts"] >= 1 and "OperationalError" in state["last_error"]
    incidents = [(e, d) for e, d in emitted if e == "worker_failed"]   # the Operations incident (telemetry)
    event, data = incidents[0]
    assert event == "worker_failed" and data["worker"] == "deliver_equity_handoffs"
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
class _Clock:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now


def _gap_scheduler(clock, steps, faults):
    async def cycle(trigger):
        return {"decision": {}}

    async def fake_sleep(seconds):
        if not steps:
            raise asyncio.CancelledError
        clock.now += timedelta(seconds=steps.pop(0))   # the next cycle starts this long after the previous one
        await asyncio.sleep(0)

    scheduler = DecisionScheduler(CycleRunner(cycle, min_manual_interval=0), sessions=MarketSessionEngine(),
                                  clock=clock, sleep=fake_sleep, record_fault=faults.append)
    scheduler.enabled, scheduler.interval, scheduler.gap_tolerance = True, 30.0, 5.0
    return scheduler


def test_a_gap_beyond_interval_plus_tolerance_is_recorded_as_a_fault():
    clock, faults = _Clock(MONDAY_ACTIVE), []
    scheduler = _gap_scheduler(clock, [30, 35, 36, 30], faults)   # 30 ok, 35 = limit ok, 36 fault, 30 ok
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.loop())
    assert len(faults) == 1 and scheduler.gap_faults == 1
    fault = faults[0]
    assert fault["gap_seconds"] == 36.0 and fault["interval_seconds"] == 30.0 and fault["tolerance_seconds"] == 5.0
    assert fault["previous_cycle_at"] < fault["cycle_at"] and fault["session"] in {"ACTIVE", "LATE_SESSION"}
    assert scheduler.status()["gap_faults"] == 1 and scheduler.status()["last_gap_fault"]["gap_seconds"] == 36.0


def test_no_gap_fault_outside_the_session_or_across_the_idle_period():
    clock, faults = _Clock(datetime(2026, 10, 5, 18, 0, tzinfo=IST)), []   # evening: idle, never a fault
    scheduler = _gap_scheduler(clock, [15, 15, 3600], faults)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.loop())
    assert faults == [] and scheduler.gap_faults == 0


def test_a_failing_fault_sink_never_stops_the_scheduler():
    clock = _Clock(MONDAY_ACTIVE)

    def broken(_):
        raise OSError("telemetry down")
    scheduler = _gap_scheduler(clock, [90, 30], [])
    scheduler.record_fault = broken
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.loop())
    assert scheduler.gap_faults == 1


# ---- T-261 (8 Oct live FAIL follow-up): readiness names the failed check -------------------------------------------

def test_ready_names_each_check_and_the_failed_one(build_app, monkeypatch):
    app, repo = build_app()
    with TestClient(app) as client:
        ok = client.get("/health/ready").json()
        monkeypatch.setattr(repo, "readable", lambda timeout=0.5: (False, "OperationalError: database is locked"))
        bad = client.get("/health/ready")
    # T-2198: `warm` (the start-up warm of the Desk's reads; switched off in unit tests, so ready at once)
    assert ok["checks"] == {"workers": True, "database": True, "config": True, "warm": True} and ok["failed_checks"] == []
    assert bad.status_code == 503 and bad.json()["failed_checks"] == ["database"]


def test_ready_is_503_when_the_config_is_not_usable(build_app, monkeypatch):
    import orchestrator.api as api_mod
    app, _ = build_app()
    monkeypatch.setattr(api_mod, "_config_check", lambda settings: (False, "database_path is not set"))
    with TestClient(app) as client:
        ready = client.get("/health/ready")
        live = client.get("/health/live")
    assert ready.status_code == 503 and ready.json()["failed_checks"] == ["config"]
    assert "database_path" in ready.json()["config_error"] and live.status_code == 200


def test_config_check_rejects_a_missing_path(tmp_path):
    from orchestrator.api import _config_check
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
