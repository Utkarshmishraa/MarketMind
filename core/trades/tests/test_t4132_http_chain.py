"""T-4132: the trades app answers through the one HTTP chain (shared.observability.http_chain): the security headers,
the one error shape with the request id, every /api/trades body kept out of the console line, the trades budget of
core/config/ui/perf-budget.json. Fails on the old app (no chain: no headers, FastAPI's bare {"detail": ...}, a plain
"Internal Server Error" text, no answer line)."""
from __future__ import annotations

import json
import logging

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from shared.observability import route_timing
from shared.observability.http_chain import HIDDEN, PRIVATE_BODY_PATHS, SECURITY_HEADERS
from shared.observability.page_timing import BUDGET_FILE
from trades.api import create_app
from trades.storage import TradeRepository

PUBLIC = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc", "/version", "/health/live", "/health/ready"}


@pytest.fixture
def app(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    route_timing.reset()
    yield create_app(repo)   # no `with`: the lifespan workers are not started
    route_timing.reset()


def answer_lines(caplog) -> list[str]:
    return [r.log_fields["line"] for r in caplog.records if getattr(r, "log_event", None) == "http_answer"]


def test_the_trades_app_installs_the_chain_once_with_its_budget_owner(app):
    assert app.state.http_chain == "trades"
    assert app.state.service_token_guard is True   # auth stays as it was


def test_every_answer_carries_the_security_headers_and_a_request_id(app):
    response = TestClient(app).get("/api/trades/outbox", headers={"x-correlation-id": "web-hop-7"})
    assert response.status_code == 200
    for name, value in SECURITY_HEADERS:
        assert response.headers[name.decode()] == value.decode()
    assert response.headers["x-correlation-id"] == "web-hop-7" and len(response.headers["x-request-id"]) == 32


def test_an_unknown_failure_answers_the_one_shape_with_the_request_id(app, monkeypatch):
    from trades import storage

    def locked(self, limit):
        raise RuntimeError("outbox table is locked")

    monkeypatch.setattr(storage.TradeRepository, "outbox_status", locked)
    response = TestClient(app, raise_server_exceptions=False).get("/api/trades/outbox")
    assert response.status_code == 500
    body = response.json()
    assert body["action"] == "answering GET /api/trades/outbox" and body["outcome"] == "failed"
    assert body["reason"] == "RuntimeError: outbox table is locked"
    assert body["detail"] == "Internal Server Error"   # what a caller reading `detail` read before
    assert response.headers["x-request-id"] in body["hint"]


def test_an_http_error_keeps_detail_for_the_web_callers(app):
    client = TestClient(app)
    bad = client.get("/api/trades/risk-day", params={"date": "19-11-2026"})
    assert bad.status_code == 422 and isinstance(bad.json()["detail"], list)   # FastAPI's validation list, unchanged
    assert bad.json()["outcome"] == "refused" and "date" in bad.json()["reason"]
    missing = client.get("/api/trades/no-such-read")
    assert missing.status_code == 404 and missing.json()["detail"] == "Not Found"


def test_a_portfolio_answer_never_reaches_the_log(app, monkeypatch, caplog):
    from trades import storage
    monkeypatch.setattr(storage.TradeRepository, "risk_day",
                        lambda self, day: {"positions": [{"tradingsymbol": "NIFTY26NOVFUT", "pnl": 98765.4}]})
    caplog.set_level(logging.INFO)
    response = TestClient(app).get("/api/trades/risk-day", params={"date": "2026-11-19"})
    assert response.status_code == 200 and response.json()["positions"][0]["pnl"] == 98765.4
    [line] = [x for x in answer_lines(caplog) if "/api/trades/risk-day" in x]
    assert f"answered {HIDDEN}" in line
    assert "98765" not in line and "NIFTY26NOVFUT" not in line
    assert "98765" not in caplog.text and "NIFTY26NOVFUT" not in caplog.text


def test_the_answer_line_uses_the_trades_budget_of_perf_budget_json(app, caplog):
    caplog.set_level(logging.INFO)
    TestClient(app).get("/api/trades/outbox")
    budget = json.loads(BUDGET_FILE.read_text(encoding="utf-8"))["apiP95Ms"]["trades"]
    [line] = [x for x in answer_lines(caplog) if "/api/trades/outbox" in x]
    assert f"budget {budget:.0f} ms" in line
    [row] = [r for r in route_timing.snapshot("trades") if r["route"] == "/api/trades/outbox"]
    assert row["budget_ms"] == budget and row["count"] == 1


def test_every_trades_route_but_the_probes_and_docs_hides_its_bodies(app):
    paths = {route.path for route in iter_route_contexts(app.routes)}
    assert len(paths) > 40, "the scan found too few routes: the router tree changed"
    shown = sorted(p for p in paths if not PRIVATE_BODY_PATHS.search(p))
    assert set(shown) <= PUBLIC, f"a trades route whose bodies would be logged: {sorted(set(shown) - PUBLIC)}"
