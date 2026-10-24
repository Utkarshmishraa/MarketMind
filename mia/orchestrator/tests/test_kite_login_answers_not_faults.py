"""Live 24 Oct (Saturday, Kite logged out): the ops board flagged market-data DEGRADING with '5xx 80 %'. Two causes:

1. Every 5xx was market-data's expected "Kite session expired" answer, and the callers asked again and again (the
   index strip every ~24 s, the market context 3 reads per Desk open). Now market-data tags that answer
   (X-MarketMind-Unavailable: kite-login + Retry-After), the request telemetry records the tag, the Operations figures
   count it apart from server faults, and decisions' callers wait for Retry-After (LoginBackoff).
2. Fast successful GETs are recorded at logging.request_success_get_sample (0.25) while every error is kept, and the
   5xx rate divided by the recorded rows: 68.7 % recorded vs 39.0 % of the requests. The rate now uses the
   sample-weighted request count.
Fails on the old code: the tagged 503s counted as errors, the rate used recorded rows, and every poll reached
market-data. SIMULATED data only."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from market_contracts.kite_session import LoginBackoff
from market_observability.client import RequestTelemetry
from market_observability.ops_minutes import minute_stats
from orchestrator import ops_board
from orchestrator.operations import Operations
from orchestrator.storage import Repository

LOGIN_HEADERS = {"Retry-After": "60", "X-MarketMind-Unavailable": "kite-login"}
EXPIRED_BODY = {"detail": "Kite session expired: log in again from MIA Settings", "status": "TOKEN_EXPIRED",
                "provider": "KITE"}


def test_request_telemetry_records_the_unavailable_tag_on_a_5xx_only(monkeypatch):
    monkeypatch.setenv("MIA_LOGGING_REQUEST_SUCCESS_GET_SAMPLE", "1")
    from market_observability import settings
    settings.reload()

    class Sink:
        dropped = 0

        def __init__(self):
            self.rows = []

        def emit(self, event, **data):
            self.rows.append(data)
    sink, app = Sink(), FastAPI()
    app.add_middleware(RequestTelemetry, client=sink)

    def login():
        return JSONResponse(EXPIRED_BODY, status_code=503, headers=LOGIN_HEADERS)

    def fault():
        return JSONResponse({"detail": "SIMULATED fault"}, status_code=503)
    # fixture routes, added without a decorator (the app-surface inventory counts @app.get declarations)
    app.add_api_route("/login", login)
    app.add_api_route("/fault", fault)
    with TestClient(app) as client:
        client.get("/login"), client.get("/fault")
    assert sink.rows[0]["status"] == 503 and sink.rows[0]["unavailable"] == "kite-login"
    assert sink.rows[1]["status"] == 503 and "unavailable" not in sink.rows[1]


def _event(i, at, status, sampled=None, unavailable=None, service="INSIGHT_DATA"):
    data = {"method": "GET", "path": "/api/market/indices", "status": status, "duration_ms": 5.0, "streaming": False}
    if sampled is not None:
        data["sampled"] = sampled
    if unavailable:
        data["unavailable"] = unavailable
    return {"event_id": f"e{i}", "service": service, "event": "http_request", "timestamp": at.isoformat(),
            "data": data}


def _fill(ops, at, *, ok_sampled=40, faults=2, login=60):
    """ok_sampled recorded 200s at sampled 0.25 (= 160 requests), faults real 503s, login tagged 503s."""
    events, i = [], 0
    for _ in range(ok_sampled):
        events.append(_event(i, at, 200, sampled=0.25)); i += 1
    for _ in range(faults):
        events.append(_event(i, at, 503)); i += 1
    for _ in range(login):
        events.append(_event(i, at, 503, unavailable="kite-login")); i += 1
    for e in events:
        ops.accept(e)
    ops.writer.flush()


def test_operations_summary_counts_faults_only_over_the_weighted_requests(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    _fill(ops, datetime.now(timezone.utc) - timedelta(minutes=5))
    m = ops.summary()["request_metrics"]["INSIGHT_DATA"]
    assert m["sample_size"] == 102 and m["requests"] == 222.0          # 160 + 2 + 60
    assert m["errors"] == 2 and m["unavailable"] == 60                  # old: errors 62 of 102 rows = 61 %
    card = ops_board.build_card("market-data", "Market data", "INSIGHT_DATA", None,
                                status={}, summary={"request_metrics": {"INSIGHT_DATA": m}},
                                probe={"services": {}}, hist={})
    assert card["rate_5xx"] == round(2 / 222, 4) and card["unavailable_answers"] == 60


def test_baseline_and_minute_figures_use_the_same_reading(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    now = datetime(2026, 10, 24, 1, 0, tzinfo=timezone.utc)
    _fill(ops, now - timedelta(days=1, minutes=30))
    with ops.store.connect() as conn:
        base = ops_board.baseline(conn, now)["INSIGHT_DATA"]
        minutes = [r for r in minute_stats(conn, "2026-10-23T00:00", "2026-10-23T01:00") if r["service"] == "INSIGHT_DATA"]
    assert base["sample_size"] == 102 and base["rate_5xx"] == round(2 / 222, 4)
    assert sum(r["server_errors"] for r in minutes) == 2


def test_status_card_reports_faults_and_login_answers_apart(tmp_path):
    from orchestrator.system_status import http_errors_source
    summary = {"window": "last hour", "request_metrics": {"INSIGHT_DATA": {
        "sample_size": 102, "requests": 222.0, "errors": 2, "unavailable": 60}}}
    out = http_errors_source(lambda: summary, lambda: datetime(2026, 10, 24, tzinfo=timezone.utc))()
    row = out["services"][0]
    assert row["requests"] == 222 and row["errors_5xx"] == 2 and row["unavailable_answers"] == 60


def test_login_backoff_follows_retry_after_and_clears_on_any_other_answer():
    now = [100.0]
    backoff = LoginBackoff(clock=lambda: now[0])
    assert backoff.note(httpx.Response(503, json=EXPIRED_BODY, headers=LOGIN_HEADERS)) is True
    assert backoff.waiting() == 60.0
    now[0] += 59
    assert backoff.waiting() == 1.0
    assert backoff.note(httpx.Response(503, json={"status": "DISCONNECTED"})) is False and backoff.waiting() == 0.0
    unconfigured = httpx.Response(503, json={"status": "UNCONFIGURED"}, headers=LOGIN_HEADERS)
    assert backoff.note(unconfigured) is True                           # not logged in at all: the same pause


def test_the_index_strip_waits_for_retry_after_instead_of_polling(tmp_path):
    from orchestrator.providers import ProviderError, ProviderManager
    from orchestrator.tests.test_runtime import make_settings
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(503, json=EXPIRED_BODY, headers=LOGIN_HEADERS)
    settings = make_settings(tmp_path / "o.sqlite3")
    manager = ProviderManager(settings, Repository(settings.database_path),
                              httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def five_polls():
        out = []
        for _ in range(5):
            try:
                await manager.fetch_kite_indices()
            except ProviderError as exc:
                out.append(str(exc))
        return out
    answers = asyncio.run(five_polls())
    assert len(answers) == 5 and all("Kite session expired" in a for a in answers)
    assert len(calls) == 1                                              # old code: 5 market-data reads


def test_the_market_context_asks_once_per_retry_after_for_every_symbol():
    from orchestrator import market_context as mc
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8005:
            return httpx.Response(404)
        seen.append(request.url.path)
        return httpx.Response(503, json=EXPIRED_BODY, headers=LOGIN_HEADERS)
    cfg = {**mc.load_config(), "cache_seconds": 0}
    svc = mc.MarketContext(cfg, client_factory=lambda timeout: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=timeout))

    async def reads():
        first = await svc._load("NIFTY")
        asked = len(seen)
        rest = [await svc._load(symbol) for symbol in ("BANKNIFTY", "NIFTY", "BANKNIFTY")]
        return [first, *rest], asked
    answers, asked = asyncio.run(reads())
    assert [a["reason"] for a in answers] == ["KITE_SESSION_EXPIRED"] * 4
    assert asked >= 1 and len(seen) == asked     # old code: every load asked market-data again (3 reads each)
