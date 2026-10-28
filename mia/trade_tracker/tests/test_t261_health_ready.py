"""T-261: Tracker /health/live, /health/ready and a real /api/tracker/status (was a constant "ok")."""
from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from trade_tracker.api import create_app
from trade_tracker.storage import TradeRepository

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")                         # no delivery attempts
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:9")  # nothing tracked, never called
    # T-2122: PERSONAL_TRADES_ENABLED is deleted; the Kite readers are stubbed instead (no server in unit tests)
    from trade_tracker import order_history, personal_trades

    async def _no_pass(*_a, **_k):
        return None

    async def _beat_only(self):
        while True:
            (getattr(self, "tick_beat", None) or (lambda: None))()
            await asyncio.sleep(30)
    monkeypatch.setattr(personal_trades.PersonalTracker, "session_pass", _no_pass)
    monkeypatch.setattr(personal_trades.PersonalTracker, "offhours_pass", _no_pass)
    monkeypatch.setattr(personal_trades.PersonalTracker, "tick_worker", _beat_only)
    monkeypatch.setattr(order_history.OrderRecorder, "poll_once", _no_pass)
    return create_app(TradeRepository(tmp_path / "tracker.sqlite3"))


def test_live_ready_and_status_report_real_state(app):
    with TestClient(app) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")
        status = client.get("/api/tracker/status").json()
    assert live.status_code == 200 and live.json()["status"] == "live"
    assert ready.status_code == 200, ready.json()
    body = ready.json()
    assert body["ready"] is True and body["database_reachable"] is True and body["failing_workers"] == []
    assert set(body["required_workers"]) == {"deliver_events", "monitor_quotes", "personal_sync"}
    assert all(w["max_silence"] for w in body["workers"].values())
    assert "seconds_since_last_ok_sync" in body["personal_sync"]
    assert status["status"] == "ok" and status["ready"] is True and status["service"] == "trade-tracker"
    assert status["workers"]["personal_sync"]["state"] == "running"


def test_a_stale_personal_sync_heartbeat_makes_ready_503_and_status_degraded(app):
    with TestClient(app) as client:
        supervisor = app.state.supervisor
        real_beat = supervisor.beat
        supervisor.beat = lambda name: None if name == "personal_sync" else real_beat(name)
        supervisor.workers["personal_sync"].last_beat = time.monotonic() - 10_000
        ready = client.get("/health/ready")
        status = client.get("/api/tracker/status")
        live = client.get("/health/live")
    assert ready.status_code == 503 and ready.json()["failing_workers"] == ["personal_sync"]
    assert ready.json()["failing"][0]["state"] == "stale"
    # status keeps HTTP 200 for its callers but no longer says "ok"; `ready: false` is what the watchdog reads
    assert status.status_code == 200 and status.json()["status"] == "degraded" and status.json()["ready"] is False
    assert live.status_code == 200


def test_ready_is_503_when_the_database_cannot_be_read(app, monkeypatch):
    import trade_tracker.api as api_mod
    monkeypatch.setattr(api_mod, "_db_check", lambda repo: (False, "OperationalError: unable to open database file"))
    with TestClient(app) as client:
        ready = client.get("/health/ready")
        status = client.get("/api/tracker/status").json()
    assert ready.status_code == 503 and ready.json()["database_reachable"] is False
    assert status["status"] == "degraded"


def test_db_check_reads_the_tracker_database(tmp_path):
    from trade_tracker.api import _db_check
    repo = TradeRepository(tmp_path / "t.sqlite3")
    assert _db_check(repo) == (True, None)
    blocked = TradeRepository(tmp_path / "missing-dir-is-a-file")
    (tmp_path / "missing-dir-is-a-file").mkdir()       # a directory where the database file should be
    ok, error = _db_check(blocked)
    assert ok is False and error


def test_a_crashing_loop_is_restarted_with_a_traceback(tmp_path, monkeypatch):
    """Injected sqlite error in the personal sync loop: the supervisor restarts it and records the traceback."""
    import sqlite3
    import trade_tracker.personal_trades as personal
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("WORKER_BACKOFF_INITIAL_SECONDS", "0.01")
    runs = {"n": 0}

    async def worker(self):
        import asyncio
        runs["n"] += 1
        self.beat()
        if runs["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        await asyncio.sleep(3600)
    monkeypatch.setattr(personal.PersonalTracker, "worker", worker)
    from market_observability.client import TelemetryClient
    incidents = []
    monkeypatch.setattr(TelemetryClient, "emit", lambda self, event, **data: incidents.append((event, data)))
    app = create_app(TradeRepository(tmp_path / "tracker.sqlite3"))
    with TestClient(app) as client:
        supervisor = app.state.supervisor
        deadline = time.time() + 5
        while time.time() < deadline and runs["n"] < 2:
            time.sleep(0.05)
        state = supervisor.states()["personal_sync"]
        ready = client.get("/health/ready")
    assert runs["n"] >= 2 and state["restarts"] >= 1 and "OperationalError" in state["last_error"]
    assert ready.status_code == 200
    failed = [d for e, d in incidents if e == "worker_failed"]
    assert failed and failed[0]["worker"] == "personal_sync" and failed[0]["level"] == "ERROR"
    assert "Traceback" in failed[0]["traceback"] and "database is locked" in failed[0]["traceback"]



def test_db_check_never_waits_the_long_busy_timeout(tmp_path):
    """A writer holding an exclusive lock must not make the health route hang (Repository.connect() would wait up to
    30 s; the Orchestrator probes the Tracker status with a 1.5 s timeout)."""
    import sqlite3
    import time
    from trade_tracker.api import _db_check
    path = tmp_path / "locked.sqlite3"
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("CREATE TABLE t (x)")
    holder.execute("BEGIN EXCLUSIVE")
    try:
        started = time.monotonic()
        ok, error = _db_check(TradeRepository(path))
        assert time.monotonic() - started < 2.0
        assert ok is False and "locked" in error
    finally:
        holder.execute("ROLLBACK")
        holder.close()


def test_ready_names_each_check_and_the_failed_one(app, monkeypatch):
    import trade_tracker.api as api_mod
    with TestClient(app) as client:
        ok = client.get("/health/ready").json()
        monkeypatch.setattr(api_mod, "_config_check", lambda repo, personal: (False, "personal-sync settings not loaded"))
        bad = client.get("/health/ready")
        status = client.get("/api/tracker/status").json()
    assert ok["checks"] == {"workers": True, "database": True, "config": True} and ok["failed_checks"] == []
    assert bad.status_code == 503 and bad.json()["failed_checks"] == ["config"]
    assert status["status"] == "degraded" and status["config_error"] == "personal-sync settings not loaded"


def test_status_reports_db_and_last_positions_read(app):
    with TestClient(app) as client:
        body = client.get("/api/tracker/status").json()
    assert body["database_reachable"] is True and body["database_error"] is None
    sync = body["personal_sync"]
    assert {"last_ok_sync_at", "seconds_since_last_ok_sync", "last_error", "last_sync_status"} <= set(sync)


def test_config_check(tmp_path):
    from types import SimpleNamespace
    from trade_tracker.api import _config_check
    repo = TradeRepository(tmp_path / "t.sqlite3")
    assert _config_check(repo, SimpleNamespace(cfg=object())) == (True, None)
    assert _config_check(repo, SimpleNamespace(cfg=None))[0] is False
