"""T-3020 (live 5 Nov 2026, 14 trades restarts: reads p95 283 ms in the 5 minutes after a restart vs 79 ms the rest of
the day): the first page reads after a start built their answers on a browser's request path, and the container was
healthy (/health/live, the compose healthcheck) before any of them was built. Now the service builds its pages' first
reads once through its own app at start-up (shared/startup_warm.py), /health/live and /health/ready answer 503
"warming" until that pass ended or its bound passed, and the first browser read after ready is served from what the
warm left. SIMULATED empty store; the Kite readers stubbed; no network. No sleeps: the held warm read waits on an
Event, the bound is a fake clock, and the test waits on the warm pass itself (bounded)."""
from __future__ import annotations

import asyncio
import threading

import pytest
from fastapi.testclient import TestClient

import shared.startup_warm as shared_warm
from shared.observability.client import STARTUP_WARM_CALLER
from trades.storage import TradeRepository
from trades.startup_reads import trades_reads

WAIT_S = 10.0


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def held(monkeypatch):
    """The real in-process getter, held on an Event until the test releases it; ``done`` is set after every read."""
    release, done, calls = threading.Event(), threading.Event(), []
    real = shared_warm.asgi_getter

    def getter(app, client=None):
        get = real(app, client)

        async def held_get(name, path):
            await asyncio.to_thread(release.wait, WAIT_S)
            calls.append(path)
            try:
                return await get(name, path)
            finally:
                if len(calls) == len(trades_reads()):
                    done.set()
        return held_get
    monkeypatch.setattr(shared_warm, "asgi_getter", getter)
    monkeypatch.setenv("STARTUP_WARM_ENABLED", "true")
    return release, done, calls


def _app(tmp_path, monkeypatch):
    """The service as test_t261_health_ready builds it: no delivery, the Kite readers stubbed (no server here)."""
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:9")
    from trades import order_history, personal_trades
    from trades.api import create_app

    async def _no_pass(*_a, **_k):
        return None

    async def _idle(self):
        await asyncio.Event().wait()
    monkeypatch.setattr(personal_trades.PersonalTracker, "session_pass", _no_pass)
    monkeypatch.setattr(personal_trades.PersonalTracker, "offhours_pass", _no_pass)
    monkeypatch.setattr(personal_trades.PersonalTracker, "tick_worker", _idle)
    monkeypatch.setattr(order_history.OrderRecorder, "poll_once", _no_pass)
    return create_app(TradeRepository(tmp_path / "tracker.sqlite3"))


def test_live_and_ready_wait_for_the_warm_and_the_first_read_after_uses_its_answer(tmp_path, monkeypatch, held):
    release, done, calls = held
    from trades import personal_trades
    builds = []
    real_closed = personal_trades.PersonalTracker.closed_trades

    def counted(self, *a, **k):
        builds.append(a)
        return real_closed(self, *a, **k)
    monkeypatch.setattr(personal_trades.PersonalTracker, "closed_trades", counted)
    app = _app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        live, ready = client.get("/health/live"), client.get("/health/ready")
        assert live.status_code == 503 and live.json()["status"] == "warming"   # old: 200 at once, nothing built
        assert ready.status_code == 503 and "warm" in ready.json()["failed_checks"]
        assert ready.json()["startup_warm"]["state"] == "warming"
        release.set()
        assert done.wait(WAIT_S)
        warm = app.state.startup_warm

        async def finished():   # the pass itself, bounded (no sleep)
            await asyncio.wait_for(asyncio.shield(warm.task), WAIT_S)
        client.portal.call(finished)
        assert client.get("/health/live").status_code == 200
        body = client.get("/health/ready").json()
        assert body["checks"]["warm"] is True and body["startup_warm"]["state"] == "warm"
        assert {r["status"] for r in body["startup_warm"]["reads"].values()} == {200}
        warm_builds = len(builds)                   # the warm's own reads of the closed legs (day score + Trades view)
        assert warm_builds >= 1
        assert client.get(dict(trades_reads())["view"]).status_code == 200
        assert len(builds) == warm_builds           # the browser's first read: the warm's kept view, no new build
    assert sorted(calls) == sorted(path for _, path in trades_reads())   # concurrent: any order


def test_a_warm_that_never_answers_stops_holding_start_up_at_its_bound():
    async def main():
        clock, hold = FakeClock(), asyncio.Event()
        warm = shared_warm.StartupWarm(20.0, (("stuck", "/x"),), monotonic=clock, service="trades")

        async def get(name, path):
            await hold.wait()
            return 200
        assert warm.warming() is False and warm.ready() is False   # not started: never holds liveness
        warm.start(get)
        await asyncio.sleep(0)
        assert warm.warming() is True and warm.ready() is False
        clock.t += 20.0
        # T-3487: liveness is free at the bound, but the warm is reported incomplete, never ready (old: ready)
        assert warm.warming() is False and warm.settled() is True
        assert warm.ready() is False and warm.snapshot()["state"] == "incomplete"
        assert warm.snapshot()["reads"]["stuck"] == {"status": None, "seconds": None, "required": True,
                                                     "outcome": "pending", "attempts": 0, "last_error": None}
        hold.set()
        await warm.task
        assert warm.ready() is True and warm.snapshot()["state"] == "warm"   # it answered later: ready from then on
    asyncio.run(main())


def test_the_warm_logs_its_pass_through_the_one_logging_path(caplog):
    async def main():
        warm = shared_warm.StartupWarm(20.0, (("ok", "/a"), ("down", "/b")), service="trades")

        async def get(name, path):
            if name == "down":
                raise RuntimeError("SIMULATED source down")
            return 200
        await warm.start(get)
    with caplog.at_level("INFO", logger="shared.startup_warm"):
        asyncio.run(main())
    record = next(r for r in caplog.records if getattr(r, "log_event", None) == "startup_warm_done")
    assert record.service == "trades" and record.not_warmed == ["down"] and record.levelname == "WARNING"
    assert record.required_not_warmed == ["down"] and record.state == "failed"


def test_a_required_read_that_answers_503_keeps_trades_not_ready_but_live(tmp_path, monkeypatch):
    """T-3508: old code counted a 503 as warmed, so /health/ready said ready with every warm read failed."""
    def getter(app, client=None):
        async def get(name, path):
            return 503 if name == "view" else 200
        return get
    monkeypatch.setattr(shared_warm, "asgi_getter", getter)
    monkeypatch.setenv("STARTUP_WARM_ENABLED", "true")
    app = _app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        warm = app.state.startup_warm

        async def finished():
            await asyncio.wait_for(asyncio.shield(warm.task), WAIT_S)
        client.portal.call(finished)
        assert client.get("/health/live").status_code == 200   # the process is live
        ready = client.get("/health/ready")
        assert ready.status_code == 503 and ready.json()["failed_checks"] == ["warm"]
        assert ready.json()["startup_warm"]["state"] == "failed"
        assert ready.json()["startup_warm"]["reads"]["view"]["outcome"] == "failed"



def test_the_warm_reads_are_the_pages_first_reads():
    reads = dict(trades_reads())
    assert reads["view"] == "/api/trades/personal/view"   # owner 8 Nov 2026: the Trades page's one read
    assert "closed" not in reads   # its lean closed list retired with the old page
    assert STARTUP_WARM_CALLER == "startup-warm"
