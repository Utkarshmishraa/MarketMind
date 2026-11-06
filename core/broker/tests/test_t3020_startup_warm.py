"""T-3020 (live 5 Nov 2026, 11 broker restarts: reads p95 0.81 s in the 5 minutes after a restart vs 0.15 s the rest of
the day): the broker was healthy (/health/live, the compose healthcheck) at once and its pages' first reads were built
on a browser's request path. Now it sends itself its pages' first reads once at start-up (shared/startup_warm.py,
src/services/startup_reads.py) and /health/live and /health/ready answer 503 "warming" until that pass ended or its
bound passed. The warm reads are mocked here (the real ones would read the AI news library and the NSE archive); no
network, no Kite. No sleeps: the held read waits on an Event."""
from __future__ import annotations

import asyncio
import threading
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

import shared.startup_warm as shared_warm
from src.services.startup_reads import BROKER_READS

WAIT_S = 10.0


def test_live_and_ready_wait_for_the_warm_then_answer(monkeypatch):
    release, done, asked = threading.Event(), threading.Event(), []

    def getter(app, client=None):
        async def get(name, path):
            await asyncio.to_thread(release.wait, WAIT_S)
            asked.append(path)
            if len(asked) == len(BROKER_READS):
                done.set()
            return 200
        return get
    monkeypatch.setattr(shared_warm, "asgi_getter", getter)
    monkeypatch.setenv("STARTUP_WARM_ENABLED", "true")
    from src.app_factory import create_app
    app = create_app()
    with TestClient(app) as client:
        live, ready = client.get("/health/live"), client.get("/health/ready")
        assert live.status_code == 503 and live.json()["status"] == "warming"   # old: 200 before anything was built
        assert ready.status_code == 503 and ready.json()["startup_warm"]["state"] == "warming"
        release.set()
        assert done.wait(WAIT_S)
        warm = app.state.startup_warm

        async def finished():   # the pass itself, bounded (no sleep)
            await asyncio.wait_for(asyncio.shield(warm.task), WAIT_S)
        client.portal.call(finished)
        assert client.get("/health/live").json()["status"] == "ok"
        body = client.get("/health/ready").json()
        assert body["startup_warm"]["state"] == "warm" and body["status"] in {"ready", "degraded"}
    assert sorted(asked) == sorted(path for _, path in BROKER_READS)


def test_switched_off_the_health_reads_answer_at_once():
    from src.app_factory import create_app
    with TestClient(create_app()) as client:   # tests/conftest.py: STARTUP_WARM_ENABLED=false
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").json()["startup_warm"]["state"] == "off"


def test_every_warm_read_is_a_get_route_of_the_broker():
    """The warm asks exactly what a page asks (the front door strips /api/broker, front-door-routes.json)."""
    from src.app_factory import create_app
    gets = {p for p, ops in create_app().openapi()["paths"].items() if "get" in ops}   # included routers are lazy
    missing = [path for _, path in BROKER_READS if urlsplit(path).path not in gets]
    assert not missing, missing
