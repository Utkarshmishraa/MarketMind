"""T-212 / T-213: health names an expired Kite session; the dashboard indices come from the Kite-built Insight
data service with honest status and timestamps. All upstream responses are SIMULATED (httpx.MockTransport)."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.contracts import DataStatus, Source
from orchestrator.providers import AUTH_FAILED, ProviderManager, kite_reset_at, kite_token_state
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 10, 5, 8, 30, tzinfo=IST)


def _row(error: str | None, attempted: datetime, status: str = "DISCONNECTED") -> dict:
    return {"source": "ZERODHA", "status": status, "last_error": error,
            "last_attempt_at": attempted.astimezone(timezone.utc).isoformat()}


# ── kite_token_state ──────────────────────────────────────────────────────────
def test_auth_failure_is_expired_and_not_configured():
    state = kite_token_state(_row(AUTH_FAILED, NOW - timedelta(minutes=1)), has_credentials=True, now=NOW)
    assert state["state"] == "expired" and "log in again" in state["detail"]


def test_stale_quote_after_the_reset_proves_the_token():
    row = _row("Source quote is older than the configured freshness limit", NOW - timedelta(minutes=5), "STALE")
    assert kite_token_state(row, has_credentials=True, now=NOW)["state"] == "connected"


def test_success_before_todays_reset_is_unverified():
    row = _row(None, datetime(2026, 10, 5, 5, 55, tzinfo=IST), "VALID")
    assert kite_token_state(row, has_credentials=True, now=NOW)["state"] == "unverified"
    assert kite_reset_at(datetime(2026, 10, 5, 5, 59, tzinfo=IST)) == datetime(2026, 10, 4, 6, 0, tzinfo=IST)


def test_network_failure_is_not_called_expired():
    row = _row("Provider request timed out", NOW - timedelta(minutes=1))
    assert kite_token_state(row, has_credentials=True, now=NOW)["state"] == "unverified"


def test_new_login_after_the_failed_call_is_unverified():
    row = _row(AUTH_FAILED, NOW - timedelta(minutes=10))
    state = kite_token_state(row, has_credentials=True, now=NOW, credentials_saved_at=NOW - timedelta(minutes=1))
    assert state["state"] == "unverified" and "new Kite login" in state["detail"]


def test_missing_credentials_are_unconfigured():
    assert kite_token_state(None, has_credentials=False, now=NOW)["state"] == "unconfigured"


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
        manager = ProviderManager(settings, repo, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        return create_app(settings, repo, manager), repo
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


def test_health_reports_expired_kite_and_probes_the_kite_insight(app_factory):
    app, repo = app_factory(_upstreams(kite_state="EXPIRED"))
    with TestClient(app) as client:
        repo.set_provider_health(Source.ZERODHA, configured=True, status=DataStatus.DISCONNECTED,
                                 attempted_at=datetime.now(timezone.utc), error_count=1, last_error=AUTH_FAILED)
        health = client.get("/health").json()
    assert health["zerodha"] == "expired" and "log in again" in health["zerodha_detail"]
    assert health["platform"] == "degraded"
    assert health["insight"] == "degraded" and health["insight_detail"] == "Kite EXPIRED"
    assert "insight_reference" not in health and "reference" not in health   # the duplicate probe of the same service is gone
    assert "configured" not in (health["zerodha"], health["insight"])


def test_health_probes_compose_service_urls(monkeypatch, app_factory, tmp_path):
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    monkeypatch.setenv("SERVER_INTERNAL_URL", "http://server:8000")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "server" and request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.host == "trades" and request.url.path == "/api/tracker/status":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.host == "market-data" and request.url.path == "/health":
            return httpx.Response(200, json={"kite_token_state": "VALID"})
        return httpx.Response(404, json={"detail": "not simulated"})

    settings = replace(make_settings(tmp_path / "docker-health.sqlite3"),
                       trade_tracker_url="http://trades:8002",
                       insight_data_url="http://market-data:8004")
    repo = Repository(settings.database_path)
    manager = ProviderManager(settings, repo, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    app = create_app(settings, repo, manager)
    with TestClient(app) as client:
        health = client.get("/health").json()

    assert health["server"] == "healthy"
    assert health["tracker"] == "healthy"
    assert health["insight"] == "healthy"


def test_health_uses_the_insight_witness_when_the_orchestrator_has_not_called_kite(app_factory):
    app, _ = app_factory(_upstreams(kite_state="VALID"))
    with TestClient(app) as client:
        health = client.get("/health").json()
    assert health["zerodha"] == "connected" and "Insight data service" in health["zerodha_detail"]
    assert health["insight"] == "healthy"


def test_provider_interpretation_calls_an_auth_failure_an_outage(app_factory):
    app, repo = app_factory(_upstreams())
    with TestClient(app) as client:
        repo.set_provider_health(Source.ZERODHA, configured=True, status=DataStatus.DISCONNECTED,
                                 attempted_at=datetime.now(timezone.utc), error_count=1, last_error=AUTH_FAILED)
        rows = client.get("/api/orchestrator/providers").json()
    zerodha = next(r for r in rows if r["source"] == "ZERODHA")
    assert zerodha["interpretation"].startswith("Outage: Kite rejected") and "not an outage" not in zerodha["interpretation"]


def test_market_indices_come_from_the_kite_insight_with_source_time(app_factory):
    app, _ = app_factory(_upstreams())
    with TestClient(app) as client:
        body = client.get("/api/market/indices").json()
    verdict = body["orchestrator"]
    assert body["breadth"] == {"advances": 13, "declines": 35, "ratio": 0.37, "constituents_quoted": 50}
    assert body["source"] == "KITE_CLOSED" and verdict["status"] == "DELAYED"
    assert verdict["observed_at"] == "2026-10-01T10:00:00+00:00" and verdict["feed"] == "INSIGHT_DATA"
    assert verdict["label"].startswith("Kite via MIA Insight data")


def test_market_indices_relay_last_session_unchanged(app_factory):
    """T-1086 contract: the relay passes each row's last_session (and its null reason) through unchanged."""
    move = {"date": "2026-10-21", "close": 22811.35, "change": 148.8, "change_pct": 0.66,
            "previous_date": "2026-10-20", "previous_close": 22662.55, "source": "KITE_DAILY_CANDLES"}
    payload = _kite_indices()
    payload["indices"][0].update(change=0.0, percent_change=0.0, last_session=move, last_session_reason=None)
    payload["indices"][1].update(last_session=None, last_session_reason="Kite daily candles unavailable: x")
    app, _ = app_factory(_upstreams(indices=payload))
    with TestClient(app) as client:
        rows = client.get("/api/market/indices").json()["indices"]
    assert rows[0]["last_session"] == move and rows[0]["last_session_reason"] is None
    assert rows[1]["last_session"] is None and rows[1]["last_session_reason"] == "Kite daily candles unavailable: x"


def test_live_label_without_timestamp_is_not_valid(app_factory):
    payload = _kite_indices(source="KITE_LIVE", stamp="")
    app, _ = app_factory(_upstreams(indices=payload))
    with TestClient(app) as client:
        verdict = client.get("/api/market/indices").json()["orchestrator"]
    assert verdict["status"] == "MISSING" and verdict["observed_at"] is None


def test_live_and_fresh_kite_indices_are_valid(app_factory):
    stamp = datetime.now(timezone.utc).astimezone(IST).isoformat()
    app, _ = app_factory(_upstreams(indices=_kite_indices(source="KITE_LIVE", stamp=stamp)))
    with TestClient(app) as client:
        assert client.get("/api/market/indices").json()["orchestrator"]["status"] == "VALID"


def test_market_indices_name_an_expired_session(app_factory):
    app, _ = app_factory(_upstreams(indices_status=503))
    with TestClient(app) as client:
        response = client.get("/api/market/indices")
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
        assert client.get("/api/market/indices").status_code == 200
    assert seen and all(u.startswith("http://127.0.0.1:8004/") for u in seen if "/api/market/indices" in u)


def test_reference_pass_through_without_timestamp_is_not_verified_live(app_factory):
    app, _ = app_factory(_upstreams(indices={"source": "NSE_LIVE", "indices": [{"symbol": "NIFTY", "last": 24600.0, "timestamp": ""}],
                                             "breadth": {"advances": 32, "declines": 18, "ratio": 1.78}}))
    with TestClient(app) as client:
        body = client.get("/api/providers/insight/market/indices").json()
    assert body["orchestrator"]["observed_at"] is None and body["orchestrator"]["label_verified"] is False
    assert body["orchestrator"]["status"] != "VALID"
