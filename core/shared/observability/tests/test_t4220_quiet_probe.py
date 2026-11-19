"""T-4220 (live 19 Nov 2026: 124 'GET /health' console lines in 10 minutes): a health or readiness probe that answered
fine and within its budget writes no console line, but is still counted by the request heartbeat; a failed or slow probe
and every other route still says its line. Each test fails on the old chain (one line per probe)."""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from shared.observability import route_timing
from shared.observability.http_chain import install_http_chain, quiet_probe


def make_app() -> FastAPI:
    app = FastAPI()
    install_http_chain(app, service="market-data")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/health/ready")
    async def ready():
        raise HTTPException(503, "starting")

    @app.get("/api/market/indices")
    async def indices():
        return {"indices": []}

    return app


def said(caplog) -> list[str]:
    return [r.log_fields["line"] for r in caplog.records if getattr(r, "log_event", None) == "http_answer"]


def test_a_good_fast_probe_is_silent_and_other_routes_still_speak(caplog):
    caplog.set_level(logging.INFO, logger="http")
    client = TestClient(make_app())
    assert client.get("/health").status_code == 200
    assert client.get("/api/market/indices").status_code == 200
    lines = said(caplog)
    assert len(lines) == 1 and lines[0].startswith("GET /api/market/indices answered 200")


def test_a_refused_probe_is_still_a_line(caplog):
    caplog.set_level(logging.INFO, logger="http")
    TestClient(make_app()).get("/health/ready")
    lines = said(caplog)
    assert len(lines) == 1 and lines[0].startswith("GET /health/ready answered 503")


def test_the_quiet_rule_is_for_a_good_in_budget_read_probe_only():
    assert quiet_probe("GET", "/health", 200, False)
    assert quiet_probe("HEAD", "/health/", 200, False)
    assert not quiet_probe("GET", "/health", 200, True)      # slow: said
    assert not quiet_probe("GET", "/health", 500, False)     # failed: said
    assert not quiet_probe("POST", "/health", 200, False)
    assert not quiet_probe("GET", "/api/health-report", 200, False)
