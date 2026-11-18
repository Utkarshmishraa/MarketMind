"""T-4132: the market-data app answers through the one HTTP chain (shared.observability.http_chain): the security
headers and request ids, the one error shape with the request id (``detail`` kept for the callers), the account,
margin, charges and Kite diagnostics bodies kept out of the console line, the market-data budget of
core/config/ui/perf-budget.json, and the Kite-login / switched-off 503 answers exactly as before. The chain costs
under 1 ms per request (microbenchmark against the old layers). Fails on the old app (no chain: no security headers,
FastAPI's bare {"detail": ...}, a plain "Internal Server Error" text, no answer line). SIMULATED Kite only; nothing is
ordered."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import statistics
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from market_data import kite as kite_module
from market_data.kite import KiteClient
from shared.contracts.kite_session import KITE_LOGIN_TAG, UNAVAILABLE_HEADER
from shared.observability import route_timing
from shared.observability.http_chain import HIDDEN, PRIVATE_BODY_PATHS, SECURITY_HEADERS, install_http_chain
from shared.observability.page_timing import BUDGET_FILE

HOLDINGS = [{"tradingsymbol": "SIMINFY", "quantity": 10, "average_price": 1543.21}]
# the market-data routes that carry the owner's account: its book, alerts, margins, charges and the Kite probes
PRIVATE = {"/api/account/{name}", "/api/account/alerts/{uuid}/history", "/api/diagnostics/kite",
           "/api/kite/order-margin", "/api/kite/basket-margin", "/api/kite/charges/today", "/api/kite/charges/legs",
           "/api/kite/test/{row_id}"}


class Kite:
    """SIMULATED Kite: one answer per path."""

    def __init__(self, answers):
        self.answers = answers

    async def get(self, url, params=None, headers=None):
        status, body = self.answers.get(url.split("api.kite.trade", 1)[-1], (200, {"status": "success", "data": {}}))
        return httpx.Response(status, json=body)


@pytest.fixture
def client_with(monkeypatch, tmp_path):
    import kite_limiter
    import market_data.api as insight_api
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore
    from shared.observability import service_token

    async def no_wait(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", no_wait)
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda: ("key", "token"))
    token = tmp_path / "service-token"
    token.write_text("sim-service-token", encoding="utf-8")
    monkeypatch.setenv(service_token.ENV, str(token))
    route_timing.reset()

    def make(answers=None, **kwargs):
        kite = KiteClient(tmp_path, client=Kite(answers or {}))
        app = insight_api.create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                     record=False)
        return TestClient(app, headers={service_token.HEADER: "sim-service-token"}, **kwargs)
    yield make
    route_timing.reset()


def answer_lines(caplog) -> list[str]:
    return [r.log_fields["line"] for r in caplog.records if getattr(r, "log_event", None) == "http_answer"]


def test_the_market_data_app_installs_the_chain_once_with_its_budget_owner(client_with):
    app = client_with().app
    assert app.state.http_chain == "market-data"
    with pytest.raises(RuntimeError):
        install_http_chain(app, service="market-data")


def test_every_answer_carries_the_security_headers_and_the_request_ids(client_with):
    response = client_with().get("/api/market/session", headers={"x-correlation-id": "web-hop-4"})
    assert response.status_code == 200
    for name, value in SECURITY_HEADERS:
        assert response.headers[name.decode()] == value.decode()
    assert response.headers["x-correlation-id"] == "web-hop-4" and len(response.headers["x-request-id"]) == 32


def test_an_unknown_failure_answers_the_one_shape_with_the_request_id(client_with, monkeypatch):
    import market_data.api as insight_api

    def broken():
        raise RuntimeError("session calendar unreadable")
    monkeypatch.setattr(insight_api, "market_session", broken)
    response = client_with(raise_server_exceptions=False).get("/api/market/session")
    assert response.status_code == 500
    body = response.json()
    assert body["action"] == "answering GET /api/market/session" and body["outcome"] == "failed"
    assert body["reason"] == "RuntimeError: session calendar unreadable"
    assert body["detail"] == "Internal Server Error"   # what a caller reading `detail` read before
    assert response.headers["x-request-id"] in body["hint"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_an_http_error_keeps_detail_for_the_callers(client_with):
    http = client_with()
    unknown = http.get("/api/account/place_order")
    assert unknown.status_code == 404 and unknown.json()["detail"] == "unknown account read"
    assert unknown.json()["outcome"] == "refused" and unknown.json()["reason"] == "unknown account read"
    bad = http.get("/api/snapshots/chain-facts", params={"symbol": "NIFTY", "at": "yesterday at the close"})
    assert bad.status_code == 422 and bad.json()["detail"] == "at must be an ISO time"
    invalid = http.get("/api/account/holdings", params={"account": "x" * 40})
    assert invalid.status_code == 422 and isinstance(invalid.json()["detail"], list)   # FastAPI's list, unchanged


def test_the_kite_login_503_answer_is_unchanged(client_with):
    http = client_with({"/portfolio/holdings": (403, {"status": "error", "error_type": "TokenException",
                                                      "message": "SIMULATED"})})
    r = http.get("/api/account/holdings")
    assert r.status_code == 503
    body = r.json()
    assert set(body) == {"detail", "status", "provider"}   # the KiteError answer, not the chain's error shape
    assert body["status"] == "TOKEN_EXPIRED" and body["provider"] == "KITE"
    assert r.headers[UNAVAILABLE_HEADER] == KITE_LOGIN_TAG and int(r.headers["retry-after"]) >= 1
    assert len(r.headers["x-request-id"]) == 32 and r.headers["x-frame-options"] == "DENY"


def test_a_switched_off_read_keeps_its_503_answer(client_with, monkeypatch):
    from market_data import kite_switches

    async def off(_name):
        return True
    monkeypatch.setattr(kite_switches, "off", off)
    r = client_with().get("/api/account/auctions")
    assert r.status_code == 503
    assert r.json() == json.loads(kite_switches.switched_off_answer().body)


def test_an_account_answer_never_reaches_the_log(client_with, caplog):
    http = client_with({"/portfolio/holdings": (200, {"status": "success", "data": HOLDINGS})})
    caplog.set_level(logging.INFO)
    response = http.get("/api/account/holdings")
    assert response.status_code == 200 and response.json()["data"] == HOLDINGS
    [line] = [x for x in answer_lines(caplog) if "/api/account/holdings" in x]
    assert f"answered {HIDDEN}" in line
    assert "SIMINFY" not in caplog.text and "1543.21" not in caplog.text
    caplog.clear()
    assert http.get("/api/diagnostics/kite").status_code == 200
    [line] = [x for x in answer_lines(caplog) if "/api/diagnostics/kite" in x]
    assert f"answered {HIDDEN}" in line


def test_exactly_the_account_routes_hide_their_bodies(client_with):
    paths = {route.path for route in iter_route_contexts(client_with().app.routes)}
    assert len(paths) > 40, "the scan found too few routes: the router tree changed"
    assert PRIVATE <= paths, f"a private route is gone or renamed: {sorted(PRIVATE - paths)}"
    hidden = {p for p in paths if PRIVATE_BODY_PATHS.search(p)}
    assert hidden == PRIVATE, f"hidden {sorted(hidden - PRIVATE)} / shown {sorted(PRIVATE - hidden)}"


def test_the_answer_line_uses_the_market_data_budget_of_perf_budget_json(client_with, caplog):
    caplog.set_level(logging.INFO)
    client_with().get("/api/market/session")
    budget = json.loads(BUDGET_FILE.read_text(encoding="utf-8"))["apiP95Ms"]["market-data"]
    [line] = [x for x in answer_lines(caplog) if "/api/market/session" in x]
    assert f"budget {budget:.0f} ms" in line
    [row] = [r for r in route_timing.snapshot("market-data") if r["route"] == "/api/market/session"]
    assert row["budget_ms"] == budget and row["count"] == 1


# --- the chain's cost per request -------------------------------------------------------------------------------
QUOTE = {"provider": "KITE", "quotes": {f"NFO:NIFTY26NOV{24000 + 50 * i}CE": {"last_price": 101.5 + i, "oi": 12345 + i,
                                                                            "depth": {"buy": [], "sell": []}}
                                         for i in range(40)}}   # an option-quotes answer of ~4 KB
ROUNDS, PER_ROUND = 15, 200
LIMIT_MS = 1.0


def _quote_app(chain: bool) -> FastAPI:
    """A quote read behind the old market-data layers (the cross-site guard; RequestTelemetry is in both, as before)
    or behind the chain (telemetry None in both, so only the chain's own layers differ)."""
    app = FastAPI()
    if chain:
        install_http_chain(app, service="market-data")
    else:
        from shared.observability.web_guard import install_cross_site_guard
        install_cross_site_guard(app)

    async def option_quotes():
        return QUOTE
    # added by call, not by decorator: the route inventory guard counts the app's own declarations
    app.add_api_route("/api/market/option-quotes", option_quotes, methods=["GET"])
    return app


async def _per_request_ms(app: FastAPI) -> float:
    """PER_ROUND quote reads straight through the ASGI app (no HTTP client, so only the app's own layers are timed)."""
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": "/api/market/option-quotes", "raw_path": b"/api/market/option-quotes", "root_path": "",
             "query_string": b"", "headers": [(b"host", b"127.0.0.1")], "client": ("127.0.0.1", 1),
             "server": ("127.0.0.1", 8004)}
    sent: list[int] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            sent.append(message["status"])
    started = time.perf_counter()
    for _ in range(PER_ROUND):
        await app(dict(scope), receive, send)
    elapsed = (time.perf_counter() - started) * 1000 / PER_ROUND
    assert sent == [200] * PER_ROUND
    return elapsed


def test_the_chain_adds_under_one_ms_per_request():
    """Interleaved rounds of the same quote read behind the old layers and behind the chain (its console line written
    to a stream, as in the container); the chain's cost is the fastest chain round minus the fastest old round (the
    least disturbed rounds: another process on the machine only ever makes a round slower)."""
    sink = logging.StreamHandler(io.StringIO())
    http_log = logging.getLogger("http")
    old_level = http_log.level
    http_log.addHandler(sink)
    http_log.setLevel(logging.INFO)
    route_timing.reset()
    try:
        old, new = _quote_app(False), _quote_app(True)

        async def measure():
            await _per_request_ms(old), await _per_request_ms(new)   # warm both
            rows = []
            for _ in range(ROUNDS):
                rows.append((await _per_request_ms(old), await _per_request_ms(new)))
            return rows
        rows = asyncio.run(measure())
    finally:
        http_log.removeHandler(sink)
        http_log.setLevel(old_level)
        route_timing.reset()
    fastest_old, fastest_new = min(o for o, _ in rows), min(n for _, n in rows)
    added = fastest_new - fastest_old
    print(f"T-4132 chain cost per request: {added:.3f} ms (fastest round old {fastest_old:.3f} ms, chain "
          f"{fastest_new:.3f} ms; median of round differences {statistics.median(n - o for o, n in rows):.3f} ms; "
          f"{ROUNDS} x {PER_ROUND} requests)")
    assert added < LIMIT_MS, f"the chain adds {added:.3f} ms per request (limit {LIMIT_MS} ms)"
