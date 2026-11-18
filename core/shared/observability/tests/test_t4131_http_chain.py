"""T-4131: the one HTTP middleware chain (shared.observability.http_chain): request lines with the correlation id,
secrets and private bodies hidden, route timings against the one budget rule, one error shape, security headers and
a body limit. Each test fails on the old code (no chain: FastAPI's {"detail": ...}, no headers, no limit, no line)."""
from __future__ import annotations

import json
import logging

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

from shared.observability import route_timing
from shared.observability.client import CentralHandler
from shared.observability.console_text import text_line
from shared.observability.errors import AppError, error_body, validation_reason
from shared.observability.http_chain import (DEFAULT_MAX_BODY_BYTES, HIDDEN, SECURITY_HEADERS, answer_line, body_text,
                                             hidden_query, install_http_chain)


class Item(BaseModel):
    symbol: str


def make_app(**kwargs) -> FastAPI:
    app = FastAPI()
    install_http_chain(app, service="market-data", **kwargs)

    @app.get("/api/market/indices")
    async def indices(token: str = ""):
        return {"indices": ["NIFTY 50"], "api_key": "abc"}

    @app.get("/api/market/missing/{symbol}")
    async def missing(symbol: str):
        raise HTTPException(404, f"No recorded quote for {symbol}")

    @app.get("/api/market/explained")
    async def explained():
        raise AppError("reading the option chain of NIFTY", "no instrument list for NFO", "log in to Kite from System",
                       status=503)

    @app.get("/api/market/broken")
    async def broken():
        raise RuntimeError("tape index out of range")

    @app.post("/api/market/items")
    async def items(item: Item):
        return {"ok": item.symbol}

    @app.post("/api/market/raw")
    async def raw(request: Request):
        return {"bytes": len(await request.body())}

    @app.get("/api/trades/active")
    async def trades():
        return {"positions": [{"symbol": "NIFTY", "pnl": 1234}]}

    return app


@pytest.fixture(autouse=True)
def _fresh_timings(monkeypatch):
    monkeypatch.delenv("MIA_LOG_COLOUR", raising=False)
    route_timing.reset()
    yield
    route_timing.reset()


def lines(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if getattr(r, "log_event", None) == "http_answer"]


def test_every_answer_carries_the_security_headers_and_the_ids():
    client = TestClient(make_app())
    response = client.get("/api/market/indices", headers={"x-correlation-id": "web-hop-1"})
    assert response.status_code == 200
    for name, value in SECURITY_HEADERS:
        assert response.headers[name.decode()] == value.decode()
    assert response.headers["x-correlation-id"] == "web-hop-1" and len(response.headers["x-request-id"]) == 32


def test_the_console_line_names_route_status_time_budget_and_id_and_hides_secrets(caplog):
    caplog.set_level(logging.INFO, logger="http")
    client = TestClient(make_app())
    response = client.get("/api/market/indices?token=s3cret&symbol=NIFTY")
    record = lines(caplog)[-1]
    line = record.log_fields["line"]
    assert line.startswith("GET /api/market/indices?token=[hidden]&symbol=NIFTY answered 200 in ")
    assert "(budget 500 ms)" in line and f"#{response.headers['x-request-id'][:6]}" in line
    assert "s3cret" not in line and '"api_key":"[REDACTED]"' in line and "abc" not in line
    assert record.levelno == logging.INFO
    # the plain console renders the ready sentence (console_text PHRASES 'http_answer')
    assert text_line({"level": "INFO", "logger": "http", "message": "http_answer", "event": "http_answer",
                      "fields": record.log_fields}) == f"INFO  {line}"


def test_the_console_line_is_never_sent_to_the_operations_log(caplog):
    caplog.set_level(logging.INFO, logger="http")
    TestClient(make_app()).get("/api/market/indices")
    sent = []

    class Client:
        service, closed = "TEST", False

        def emit(self, event, **data):
            sent.append(event)

    CentralHandler(Client()).emit(lines(caplog)[-1])
    assert sent == []   # RequestTelemetry's http_request row is the central copy


def test_private_bodies_are_never_shown():
    assert body_text(b'{"positions": [{"pnl": 5}]}', "/api/trades/active") == HIDDEN
    assert body_text(b'{"holdings": 1}', "/zerodha/portfolio/holdings") == HIDDEN
    assert body_text(b'{"password": "x", "symbol": "NIFTY"}', "/api/login") == '{"password":"[REDACTED]","symbol":"NIFTY"}'
    assert body_text(b"x" * 500, "/api/market/indices").endswith("... (500 bytes)")
    assert hidden_query("api_key=1&access_token=2&ts=NIFTY") == "api_key=[hidden]&access_token=[hidden]&ts=NIFTY"


def test_a_long_body_is_cut_before_it_is_redacted_and_a_secret_in_the_shown_part_stays_hidden():
    """T-4132: only REDACT_WINDOW characters of a body are redacted (the whole 4 KB capture cost ~0.3 ms on every
    market-data quote answer); a secret that starts in the shown part is still redacted whole."""
    from shared.observability.http_chain import CONSOLE_BODY, REDACT_WINDOW
    raw = (b'{"quotes": "' + b"y" * 120 + b'", "access_token": "SIMSECRET1234567890", "rest": "' + b"z" * 4000)[:4096]
    shown = body_text(raw, "/api/market/option-quotes", total=9000)
    assert "SIMSECRET" not in shown and "[REDACTE" in shown and shown.endswith("... (9,000 bytes)")
    assert len(shown) <= CONSOLE_BODY + len("... (9,000 bytes)") and REDACT_WINDOW >= 2 * CONSOLE_BODY
    assert body_text(b'{"checks": [{"name": "margins"}]}', "/api/diagnostics/kite") == HIDDEN
    # a whole body with a secret-named field in the shown part is still walked and hidden by name
    named = json.dumps({"email": "sim@example.invalid", "rows": ["r" * 50] * 20}).encode()
    assert len(named) > REDACT_WINDOW
    shown = body_text(named, "/api/market/indices")
    assert "sim@example" not in shown and shown.startswith('{"email":"[REDACTED]"')
    # a long quote answer without such a name is shown from its raw start (instrument_token is no secret)
    quote = json.dumps({"instrument_token": 12345, "last_price": 101.5, "rows": ["q" * 50] * 20}).encode()
    assert body_text(quote, "/api/market/quotes").startswith('{"instrument_token": 12345, "last_price": 101.5')


def test_a_trades_answer_line_hides_its_body(caplog):
    caplog.set_level(logging.INFO, logger="http")
    TestClient(make_app()).get("/api/trades/active")
    line = lines(caplog)[-1].log_fields["line"]
    assert line.endswith(f"answered {HIDDEN}") and "1234" not in line


def test_route_timings_use_the_route_template_and_the_one_budget_rule(caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="http")
    monkeypatch.setattr(route_timing, "budget_ms", lambda service, route: 0.0)   # every answer is over a 0 ms budget
    client = TestClient(make_app())
    client.get("/api/market/missing/NIFTY")
    client.get("/api/market/missing/BANKNIFTY")
    rows = {r["route"]: r for r in route_timing.snapshot("market-data")}
    assert rows["/api/market/missing/{symbol}"]["count"] == 2 and rows["/api/market/missing/{symbol}"]["over_budget"] == 2
    record = lines(caplog)[-1]
    assert "(slow: budget 0 ms)" in record.log_fields["line"] and record.levelno == logging.WARNING


def test_the_budget_comes_from_perf_budget_json():
    # perf-budget.json apiP95Ms: trades 300, market-data 500 (no number of the chain's own)
    assert route_timing.budget_ms("trades", "/api/trades/unlisted-route") == 300.0
    assert route_timing.budget_ms("market-data", "/api/unlisted") == 500.0


def test_http_errors_answer_the_one_shape_and_keep_detail():
    body = TestClient(make_app()).get("/api/market/missing/NIFTY").json()
    assert body == {"action": "answering GET /api/market/missing/{symbol}", "outcome": "refused",
                    "reason": "No recorded quote for NIFTY", "hint": "check the name or the address",
                    "detail": "No recorded quote for NIFTY"}


def test_an_app_error_says_action_reason_and_hint_with_its_status():
    response = TestClient(make_app()).get("/api/market/explained")
    assert response.status_code == 503
    assert response.json() == {"action": "reading the option chain of NIFTY", "outcome": "failed",
                               "reason": "no instrument list for NFO", "hint": "log in to Kite from System",
                               "detail": "no instrument list for NFO"}


def test_a_validation_error_names_the_field():
    response = TestClient(make_app()).post("/api/market/items", json={})
    body = response.json()
    assert response.status_code == 422 and body["outcome"] == "refused" and body["reason"].startswith("symbol: ")
    assert isinstance(body["detail"], list)   # FastAPI's own list, for callers that read it


def test_an_unexpected_exception_is_answered_in_words_not_internal_server_error(caplog):
    caplog.set_level(logging.INFO)
    response = TestClient(make_app(), raise_server_exceptions=False).get("/api/market/broken")
    body = response.json()
    assert response.status_code == 500
    assert body["action"] == "answering GET /api/market/broken" and body["outcome"] == "failed"
    assert body["reason"] == "RuntimeError: tape index out of range"
    assert body["hint"].startswith("the error is logged with request id ")
    logged = [r for r in caplog.records if getattr(r, "log_event", None) == "http_unhandled"]
    assert logged and logged[0].exc_info and body["hint"].endswith(logged[0].log_fields["request_id"])
    assert lines(caplog)[-1].log_fields["line"].startswith("GET /api/market/broken answered 500 ")


def test_an_unexpected_exception_answer_carries_the_security_headers_and_the_ids():
    # T-4132: Starlette answers an unhandled exception outside the chain's middleware; the answer still carries them
    response = TestClient(make_app(), raise_server_exceptions=False).get("/api/market/broken",
                                                                          headers={"x-correlation-id": "web-hop-5"})
    assert response.status_code == 500
    for name, value in SECURITY_HEADERS:
        assert response.headers[name.decode()] == value.decode()
    assert response.headers["x-correlation-id"] == "web-hop-5"
    assert response.headers["x-request-id"] in response.json()["hint"]


def test_a_cancelled_request_answers_503_through_a_guard_installed_before_the_chain():
    # T-4132: the broker and trades install their service-token guard (a BaseHTTPMiddleware) before the chain; a
    # cancellation seen through it became "No response returned" and a 500 instead of the 503 the callers read
    import asyncio
    app = FastAPI()

    @app.middleware("http")
    async def guard(request, call_next):
        return await call_next(request)

    install_http_chain(app, service="broker")

    @app.get("/_cancelled")
    async def cancelled():
        raise asyncio.CancelledError()

    response = TestClient(app).get("/_cancelled")
    assert response.status_code == 503
    body = response.json()
    assert body["detail"] == "request_cancelled" and body["reason"] == "server_shutting_down"
    assert body["outcome"] == "failed" and body["action"] == "answering GET /_cancelled"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_declared_body_over_the_limit_is_refused_before_the_handler():
    client = TestClient(make_app(max_body_bytes=10))
    response = client.post("/api/market/raw", content=b"x" * 11)
    assert response.status_code == 413
    assert response.json()["reason"] == "the body has 11 bytes; the limit is 10"
    assert client.post("/api/market/raw", content=b"x" * 10).json() == {"bytes": 10}


def test_a_streamed_body_over_the_limit_is_refused_too():
    def chunks():
        yield b"x" * 8
        yield b"x" * 8

    response = TestClient(make_app(max_body_bytes=10)).post("/api/market/raw", content=chunks())
    assert response.status_code == 413 and response.json()["outcome"] == "refused"


def test_the_default_limit_is_one_mebibyte_and_the_chain_installs_once():
    assert DEFAULT_MAX_BODY_BYTES == 1024 * 1024
    app = make_app()
    with pytest.raises(RuntimeError, match="already installed"):
        install_http_chain(app, service="market-data")


def test_the_cross_site_guard_stays_on():
    response = TestClient(make_app()).post("/api/market/items", json={"symbol": "X"},
                                           headers={"origin": "https://evil.example"})
    assert response.status_code == 403


def test_error_body_rules():
    with pytest.raises(ValueError):
        error_body("x", "oops", "y")
    assert error_body("reading", "failed", "access_token=abc")["reason"] == "access_token=[REDACTED]"
    assert validation_reason([{"loc": ["query", "ts"], "msg": "field required"}]) == "query ts: field required"


def test_answer_line_colours_only_when_asked():
    plain = answer_line("GET", "/x", 503, 12, 500, "abcdef123")
    assert plain == "GET /x answered 503 in 12 ms (budget 500 ms) #abcdef" and "\x1b" not in plain
    assert "\x1b[31m503" in answer_line("GET", "/x", 503, 12, 500, "abcdef123", colour=True)
