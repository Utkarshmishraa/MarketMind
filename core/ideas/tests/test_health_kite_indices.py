"""T-212 / T-213: health names an expired Kite session; the dashboard indices come from the Kite-built Insight
data service with honest status and timestamps. All upstream responses are SIMULATED (httpx.MockTransport)."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.market_client import MarketClient, kite_token_state
from ideas.storage import Repository
from ideas.tests.test_runtime import make_settings

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 10, 5, 8, 30, tzinfo=IST)


# ── kite_token_state (T-2144: market-data judges the token; this service makes no Kite call of its own) ────────
def test_market_data_valid_is_connected():
    state = kite_token_state({"state": "VALID", "detail": "Kite token valid"}, has_credentials=True, now=NOW)
    assert state["state"] == "connected" and "market-data" in state["detail"] and state["checked_at"]


def test_market_data_expired_is_expired_and_says_log_in():
    state = kite_token_state({"state": "EXPIRED", "detail": "TokenException"}, has_credentials=True, now=NOW)
    assert state["state"] == "expired" and "log in again" in state["detail"]


def test_no_answer_or_no_judgement_is_unverified_never_connected():
    for witness in (None, {}, {"state": "UNREACHABLE"}, {"state": "UNVERIFIED"}):
        state = kite_token_state(witness, has_credentials=True, now=NOW)
        assert state["state"] == "unverified" and state["checked_at"] is None


def test_missing_credentials_are_unconfigured():
    assert kite_token_state({"state": "VALID"}, has_credentials=False, now=NOW)["state"] == "unconfigured"


# ── API ───────────────────────────────────────────────────────────────────────
def _kite_indices(source="KITE_CLOSED", stamp="2026-10-01T15:30:00+05:30"):
    return {"source": source, "provider": "KITE",
            "indices": [{"symbol": "NIFTY", "name": "NIFTY 50", "last": 24611.1, "timestamp": stamp},
                        {"symbol": "BANKNIFTY", "name": "NIFTY BANK", "last": 54001.0, "timestamp": ""}],
            "vix": {"current": 14.46, "change": 0.9, "percent_change": 6.6},
            "breadth": {"advances": 13, "declines": 35, "ratio": 0.37, "constituents_quoted": 50}}


@pytest.fixture
def app_factory(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "false")
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")

    def build(handler, *, insight_url: str = "http://127.0.0.1:8004"):
        settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url=insight_url)
        repo = Repository(settings.database_path)
        market = MarketClient(settings, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        return create_app(settings, repo, market=market), repo
    return build


def _upstreams(kite_state="EXPIRED", indices=None, indices_status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path   # owner 20 Oct: one Insight data service (INSIGHT_DATA_BASE_URL) answers every path
        if path == "/health":
            return httpx.Response(200, json={"status": "degraded", "kite_logged_in": kite_state == "VALID",
                                             "kite_token_state": kite_state, "kite_token_detail": f"Kite {kite_state}"})
        if path == "/api/market/indices":
            if indices_status != 200:
                return httpx.Response(indices_status, json={"detail": "Kite session expired", "status": "TOKEN_EXPIRED"})
            return httpx.Response(200, json=indices or _kite_indices())
        return httpx.Response(404, json={"detail": "not simulated"})
    return handler


def test_health_probes_compose_service_urls(monkeypatch, app_factory, tmp_path):
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    monkeypatch.setenv("SERVER_INTERNAL_URL", "http://broker:8000")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "broker" and request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.host == "trades" and request.url.path == "/api/trades/status":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.host == "market-data" and request.url.path == "/health":
            return httpx.Response(200, json={"kite_token_state": "VALID"})
        return httpx.Response(404, json={"detail": "not simulated"})

    settings = replace(make_settings(tmp_path / "docker-health.sqlite3"),
                       trade_tracker_url="http://trades:8002",
                       insight_data_url="http://market-data:8004")
    repo = Repository(settings.database_path)
    market = MarketClient(settings, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    app = create_app(settings, repo, market=market)
    with TestClient(app) as client:
        health = client.get("/health").json()

    assert health["server"] == "healthy"
    assert health["tracker"] == "healthy"
    assert health["insight"] == "healthy"


def test_health_uses_the_insight_witness_when_the_orchestrator_has_not_called_kite(app_factory):
    app, _ = app_factory(_upstreams(kite_state="VALID"))
    with TestClient(app) as client:
        health = client.get("/health").json()
    assert health["zerodha"] == "connected" and "market-data service" in health["zerodha_detail"]
    assert health["insight"] == "healthy"


def test_market_indices_come_from_the_kite_insight_with_source_time(app_factory):
    app, _ = app_factory(_upstreams())
    with TestClient(app) as client:
        body = client.get("/api/ideas/market/indices").json()
    verdict = body["orchestrator"]
    assert body["breadth"] == {"advances": 13, "declines": 35, "ratio": 0.37, "constituents_quoted": 50}
    assert body["source"] == "KITE_CLOSED" and verdict["status"] == "DELAYED"
    assert verdict["observed_at"] == "2026-10-01T10:00:00+00:00" and verdict["feed"] == "INSIGHT_DATA"
    assert verdict["label"].startswith("Kite via Insight data")


def test_market_indices_relay_last_session_unchanged(app_factory):
    """T-1086 contract: the relay passes each row's last_session (and its null reason) through unchanged."""
    move = {"date": "2026-10-21", "close": 22811.35, "change": 148.8, "change_pct": 0.66,
            "previous_date": "2026-10-20", "previous_close": 22662.55, "source": "KITE_DAILY_CANDLES"}
    payload = _kite_indices()
    payload["indices"][0].update(change=0.0, percent_change=0.0, last_session=move, last_session_reason=None)
    payload["indices"][1].update(last_session=None, last_session_reason="Kite daily candles unavailable: x")
    app, _ = app_factory(_upstreams(indices=payload))
    with TestClient(app) as client:
        rows = client.get("/api/ideas/market/indices").json()["indices"]
    assert rows[0]["last_session"] == move and rows[0]["last_session_reason"] is None
    assert rows[1]["last_session"] is None and rows[1]["last_session_reason"] == "Kite daily candles unavailable: x"


def test_live_label_without_timestamp_is_not_valid(app_factory):
    payload = _kite_indices(source="KITE_LIVE", stamp="")
    app, _ = app_factory(_upstreams(indices=payload))
    with TestClient(app) as client:
        verdict = client.get("/api/ideas/market/indices").json()["orchestrator"]
    assert verdict["status"] == "MISSING" and verdict["observed_at"] is None


def test_live_and_fresh_kite_indices_are_valid(app_factory):
    stamp = datetime.now(timezone.utc).astimezone(IST).isoformat()
    app, _ = app_factory(_upstreams(indices=_kite_indices(source="KITE_LIVE", stamp=stamp)))
    with TestClient(app) as client:
        assert client.get("/api/ideas/market/indices").json()["orchestrator"]["status"] == "VALID"


def test_market_indices_name_an_expired_session(app_factory):
    app, _ = app_factory(_upstreams(indices_status=503))
    with TestClient(app) as client:
        response = client.get("/api/ideas/market/indices")
    # 7 Oct: an unavailable provider answers 200 with status UNAVAILABLE (a browser must not count a failed request).
    body = response.json()
    assert response.status_code == 200 and body["status"] == "UNAVAILABLE" and body["indices"] == []
    assert "Kite session expired" in body["detail"] and body["orchestrator"]["status"] == "UNAVAILABLE"


def test_market_indices_never_use_a_non_local_address(app_factory):
    # owner 20 Oct: a remote address is refused (loopback guard) and the local service answers instead
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return _upstreams()(request)
    app, _ = app_factory(handler, insight_url="http://137.23.42.11:8000")
    with TestClient(app) as client:
        assert client.get("/api/ideas/market/indices").status_code == 200
    assert seen and all(u.startswith("http://127.0.0.1:8004/") for u in seen if "/api/market/indices" in u)


