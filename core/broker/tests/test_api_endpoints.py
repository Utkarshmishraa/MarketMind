import asyncio
import sys
from pathlib import Path

from fastapi import APIRouter
from fastapi.testclient import TestClient


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.app_factory import create_app  # noqa: E402


def _sample_news_item(item_id: str = "raw-1") -> dict:
    return {
        "id": item_id,
        "title": "Sample headline",
        "description": "Sample description",
        "source": "Source A | Source B",
        "publishedAt": "2026-07-01T00:00:00+00:00",
        "signal": "BUY",
        "confidence": 0.82,
        "tickers": ["NIFTY50"],
        "region": "IN",
        "marketCapBucket": "LARGE",
        "sectors": ["Macro"],
        "macroFactors": ["rate-cycle"],
        "verification": {
            "verified": True,
            "sources": ["Source A", "Source B"],
            "sourceCount": 2,
            "clusterSize": 2,
        },
        "rankScore": 91.2,
        "whyThisCall": "Buy idea because confidence is strong.",
        "aiPreview": {
            "model": "server-local-lite",
            "runId": "run-raw-1",
            "keyTakeaways": ["k1", "k2"],
        },
    }


def test_health_endpoint_ok():
    app = create_app()
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_live_and_ready_endpoints_and_request_ids():
    app = create_app()
    client = TestClient(app)

    response = client.get(
        "/health/ready",
        headers={"X-Request-ID": "req-123", "X-Correlation-ID": "corr-456"},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-123"
    assert response.headers["X-Correlation-ID"] == "corr-456"
    assert response.json()["status"] in {"ready", "degraded"}
    assert response.json()["service"] == "server"

    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"


def test_request_logging_returns_503_for_cancelled_requests():
    app = create_app()
    router = APIRouter()

    @router.get("/_cancelled")
    async def _cancelled():
        raise asyncio.CancelledError()

    app.include_router(router)
    client = TestClient(app)

    response = client.get("/_cancelled")

    assert response.status_code == 503
    assert response.json()["detail"] == "request_cancelled"
    assert response.json()["reason"] == "server_shutting_down"


def test_sources_endpoint_lists_sources_without_models(monkeypatch):
    from src.services import market_feed

    monkeypatch.setattr(market_feed, "refresh_cache", lambda force=False: {
        "source_stats": [], "fetch_errors": [], "fetched_at": None, "dedupe_mode": "python-heuristic"})
    body = TestClient(create_app()).get("/sources").json()
    assert body["dedupeMode"] == "python-heuristic" and "supportedModels" not in body


def test_news_list_endpoint_contract(monkeypatch):
    from src.controllers import news_controller

    sample_item = _sample_news_item()

    def fake_list_news(**_kwargs):
        return {
            "items": [sample_item],
            "total": 1,
            "page": {
                "offset": 0,
                "limit": 18,
                "returned": 1,
                "hasMore": False,
                "nextOffset": None,
            },
            "marketMood": {
                "bias": "balanced",
                "topFactors": [{"factor": "rate-cycle", "count": 1}],
            },
            "ingestion": {
                "sourceCount": 2,
                "totalRawFetched": 2,
                "dedupeMode": "python-heuristic",
                "errors": [],
            },
            "supportedModels": ["server-local-lite"],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        }

    monkeypatch.setattr(news_controller, "list_news", fake_list_news)

    app = create_app()
    client = TestClient(app)

    response = client.get("/news")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == "raw-1"
    assert body["items"][0]["verification"]["sourceCount"] == 2


def test_news_refresh_queues_background_refresh(monkeypatch):
    from src.controllers import news_feed_controller
    from src.controllers import news_controller

    captured = {"force": None, "refresh_started": False}

    def fake_list_news(**kwargs):
        captured["force"] = kwargs.get("force")
        return {
            "items": [],
            "total": 0,
            "page": {
                "offset": 0,
                "limit": 18,
                "returned": 0,
                "hasMore": False,
                "nextOffset": None,
            },
            "marketMood": {"bias": "balanced", "topFactors": []},
            "ingestion": {
                "sourceCount": 0,
                "totalRawFetched": 0,
                "dedupeMode": "python-heuristic",
                "errors": [],
            },
            "supportedModels": ["server-local-lite"],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        }

    monkeypatch.setattr(news_controller, "list_news", fake_list_news)

    app = create_app()
    client = TestClient(app)

    response = client.get("/news?refresh=true")   # T-1257: an old client's refresh=true starts nothing (no writer)
    assert response.status_code == 200
    assert captured["force"] is False
    assert not hasattr(news_feed_controller, "start_news_refresh")


def test_news_detail_endpoint_contract(monkeypatch):
    from src.controllers import news_controller

    base = _sample_news_item(item_id="raw-detail")

    def fake_get_news_item(item_id: str, force: bool, owner: bool = False):
        if item_id != "raw-detail":
            return None
        detail = dict(base)
        detail["aiAnalysis"] = {
            "model": "server-local-lite",
            "runId": "run-raw-detail",
            "thesis": "Sample thesis",
            "confidenceRationale": "High source agreement.",
            "keyTakeaways": ["k1", "k2"],
            "riskFlags": ["Risk can change"],
            "explain": {
                "inSimpleWords": "Sample in simple words",
                "whyThisSuggestion": "Sample why",
            },
        }
        detail["fullSpec"] = {
            "objective": "sample",
            "pipeline": ["fetch", "score"],
            "localModel": "server-local-lite",
            "supportedModels": ["server-local-lite"],
            "sourceConsensus": base["verification"],
        }
        detail["recommendation"] = {
            "priority": "high",
            "reason": "Strong source agreement.",
            "confidence": 0.82,
            "risk": "low",
            "financial_impact": "Signal=BUY, rank=91.2",
            "suggested_action": "Review and decide.",
            "deadline": "Before next refresh cycle",
        }
        return detail

    monkeypatch.setattr(news_controller, "get_news_item", fake_get_news_item)

    app = create_app()
    client = TestClient(app)

    ok = client.get("/news/raw-detail?ai_model=server-local-lite")  # T-177: old clients' ai_model is ignored, not 422
    missing = client.get("/news/missing")

    assert ok.status_code == 200
    assert ok.json()["recommendation"]["priority"] == "high"
    assert missing.status_code == 404


def test_domain_endpoints_contracts(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(
        news_controller,
        "get_ledger_maintenance_view",
        lambda: {
            "summary": {"records": 1, "feedSources": 1, "lowConfidence": 0, "avgConfidence": 0.8},
            "sources": [{"sourceId": "s1", "source": "S1", "region": "IN", "ok": True, "totalFetched": 1}],
            "errors": [],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        news_controller,
        "get_orders_view",
        lambda: {
            "summary": {"tracked": 1, "buy": 1, "sell": 0, "watch": 0},
            "orders": [
                {
                    "id": "o1",
                    "title": "Order 1",
                    "action": "BUY",
                    "priority": "high",
                    "confidence": 0.82,
                    "suggestedAction": "Review",
                    "sourceCount": 2,
                    "reason": "Strong",
                }
            ],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        news_controller,
        "get_portfolio_view",
        lambda: {   # T-436: holdings from the Kite snapshot, never news rows with a bias
            "status": "OK",
            "reason": None,
            "source": "zerodha",
            "positions": [{"symbol": "INFY", "quantity": 1, "avgPrice": 1500.0, "ltp": 1510.0, "pnl": 10.0,
                           "dataComplete": True}],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        news_controller,
        "get_audit_view",
        lambda: {
            "summary": {
                "avgVerificationSources": 2.0,
                "duplicateCompressionPct": 10,
                "activeSourceFeeds": 1,
                "weakStories": 0,
            },
            "sourceHealth": [{"sourceId": "s1", "source": "S1", "region": "IN", "ok": True, "totalFetched": 1}],
            "weakStories": [],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(
        news_controller,
        "get_settings_view",
        lambda: {
            "summary": {
                "service": "server",
                "port": 8000,
                "scheduler": "Enabled (15m)",
                "gpu": "Unavailable (cpu)",
                "npu": "Unavailable (unknown)",
                "dbSizeBytes": 0,
            },
            "supportedModels": ["server-local-lite"],
            "settings": [{"key": "Service", "value": "server"}],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        },
    )

    app = create_app()
    client = TestClient(app)

    for route in ("/ledger-maintenance", "/orders", "/portfolio", "/audit", "/settings"):
        response = client.get(route)
        assert response.status_code == 200


def test_retired_calibration_routes_are_gone_and_signal_params_are_fixed():
    """T-2455: the signal calibration stack is deleted; the scan reads fixed, source-stated parameters."""
    client = TestClient(create_app())
    for method, route in (("post", "/wealth/backtest/calibrate"), ("get", "/wealth/backtest/calibration/current"),
                          ("get", "/wealth/backtest/calibration/profiles"), ("get", "/wealth/backtest/calibration/history")):
        assert getattr(client, method)(route).status_code in (404, 405), route
    from src.services.signal_params import SIGNAL_PARAMS
    assert SIGNAL_PARAMS["buy_score_threshold"] == 0.75 and "actionable_confidence_floor" not in SIGNAL_PARAMS
    assert len(SIGNAL_PARAMS) == 55
