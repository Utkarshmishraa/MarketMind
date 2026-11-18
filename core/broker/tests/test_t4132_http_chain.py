"""T-4132: the broker app answers through the one HTTP chain (shared.observability.http_chain): the security headers,
the one error shape with the request id, the portfolio, account, order and Kite session bodies kept out of the
console line, the broker budget of core/config/ui/perf-budget.json, a body limit that still takes the largest upload.
Fails on the old app (no chain: no headers, a plain "Internal Server Error" text, no answer line, positions and
holdings routes not covered by the hidden list)."""
from __future__ import annotations

import json
import logging

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from shared.observability import route_timing
from shared.observability.http_chain import (DEFAULT_MAX_BODY_BYTES, HIDDEN, PRIVATE_BODY_PATHS, SECURITY_HEADERS,
                                             BodyLimit)
from shared.observability.page_timing import BUDGET_FILE

# every broker route whose request or answer carries the owner's positions, holdings, margins, orders, GTTs, fills,
# portfolios, accounts or the Kite session: none of their bodies may reach a log line
PRIVATE_ROUTES = {
    "/portfolio", "/orders", "/accounts", "/accounts/{account_id}", "/accounts/{account_id}/activate", "/active",
    "/kite/accounts", "/kite/credentials", "/kite/login", "/kite/connect", "/kite/complete", "/kite/disconnect",
    "/kite/status", "/kite/diagnostics", "/kite/positions", "/kite/margins", "/kite/orders", "/kite/orders/history",
    "/kite/trades/history", "/kite/gtts", "/kite/trade-journal", "/kite/trade-journal/capture",
    "/kite/tradebook/import", "/zerodha/holdings", "/zerodha/holdings/mutual-funds", "/zerodha/holdings/sync",
    "/zerodha/portfolios", "/zerodha/portfolio/{portfolio_id}", "/zerodha/portfolio/{portfolio_id}/import-csv",
    "/zerodha/portfolio-analysis", "/zerodha/chart/view/mine", "/session/notes", "/session/screenshots",
}


@pytest.fixture
def app():
    from src.app_factory import create_app
    route_timing.reset()
    yield create_app()
    route_timing.reset()


def answer_lines(caplog) -> list[str]:
    return [r.log_fields["line"] for r in caplog.records if getattr(r, "log_event", None) == "http_answer"]


def test_the_broker_app_installs_the_chain_once_with_its_budget_owner(app):
    assert app.state.http_chain == "broker"
    assert app.state.service_token_guard is True   # auth stays as it was


def test_every_answer_carries_the_security_headers_and_a_request_id(app):
    response = TestClient(app).get("/version", headers={"x-correlation-id": "web-hop-9"})
    assert response.status_code == 200
    for name, value in SECURITY_HEADERS:
        assert response.headers[name.decode()] == value.decode()
    assert response.headers["x-correlation-id"] == "web-hop-9" and len(response.headers["x-request-id"]) == 32


def test_an_unknown_failure_answers_the_one_shape_with_the_request_id(app, monkeypatch):
    from src.controllers import news_controller

    def broken():
        raise RuntimeError("holdings snapshot store is locked")

    monkeypatch.setattr(news_controller, "get_portfolio_view", broken, raising=False)
    response = TestClient(app, raise_server_exceptions=False).get("/portfolio")
    assert response.status_code == 500
    body = response.json()
    assert body["action"] == "answering GET /portfolio" and body["outcome"] == "failed"
    assert body["reason"] == "RuntimeError: holdings snapshot store is locked"
    assert body["detail"] == "Internal Server Error"   # what a caller reading `detail` read before
    assert response.headers["x-request-id"] in body["hint"]


def test_an_http_error_keeps_detail_for_the_web_callers(app):
    client = TestClient(app)
    both = client.get("/zerodha/holdings", params={"account": "both"})
    assert both.status_code == 422 and both.json()["detail"] == "holdings are read one account at a time (a or b)"
    assert both.json()["reason"] == both.json()["detail"] and both.json()["outcome"] == "refused"
    missing = client.get("/no-such-read")
    assert missing.status_code == 404 and missing.json()["detail"] == "Not Found"


def test_a_portfolio_answer_never_reaches_the_log(app, tmp_path, monkeypatch, caplog):
    from src.services import portfolio_service
    monkeypatch.setattr(portfolio_service, "_DATA_DIR", tmp_path)
    (tmp_path / "holdings_snapshot.json").write_text(json.dumps({
        "holdings": [{"symbol": "INFY", "quantity": 917, "avgPrice": 1500.0, "ltp": 1520.5, "pnl": 18339.5,
                      "dataComplete": True}], "syncedAt": "2026-11-19T03:00:00+00:00", "broker": "zerodha"}),
        encoding="utf-8")
    caplog.set_level(logging.INFO)
    response = TestClient(app).get("/portfolio")
    assert response.status_code == 200 and response.json()["positions"][0]["pnl"] == 18339.5
    [line] = [x for x in answer_lines(caplog) if "GET /portfolio " in x]
    assert f"answered {HIDDEN}" in line
    assert "18339" not in caplog.text and "INFY" not in line


def test_the_answer_line_uses_the_broker_budget_of_perf_budget_json(app, caplog):
    caplog.set_level(logging.INFO)
    TestClient(app).get("/version")
    budget = json.loads(BUDGET_FILE.read_text(encoding="utf-8"))["apiP95Ms"]["broker"]
    [line] = [x for x in answer_lines(caplog) if "GET /version " in x]
    assert f"budget {budget:.0f} ms" in line


def test_every_portfolio_account_and_kite_route_hides_its_bodies(app):
    paths = {route.path for route in iter_route_contexts(app.routes)}
    gone = sorted(PRIVATE_ROUTES - paths)
    assert not gone, f"listed private routes the broker no longer serves: update PRIVATE_ROUTES: {gone}"
    shown = sorted(p for p in PRIVATE_ROUTES if not PRIVATE_BODY_PATHS.search(p))
    assert not shown, f"a portfolio or account route whose bodies would be logged: {shown}"
    # every Kite route but the index dashboard reads is hidden too
    assert all(PRIVATE_BODY_PATHS.search(p) for p in paths if p.startswith("/kite/")
               and not p.startswith("/kite/dashboard/"))


def test_the_body_limit_still_takes_the_largest_upload(app):
    from src.app_factory import BODY_FRAME, max_body_bytes
    from src.controllers.session_controller import Screenshot
    image = max(m.max_length for m in Screenshot.model_fields["image_base64"].metadata
                if getattr(m, "max_length", None))
    assert max_body_bytes() >= image + BODY_FRAME > DEFAULT_MAX_BODY_BYTES
    [limit] = [m.kwargs["max_bytes"] for m in app.user_middleware if m.cls is BodyLimit]
    assert limit == max_body_bytes()
