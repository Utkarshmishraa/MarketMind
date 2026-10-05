import asyncio
import sys
from pathlib import Path

from fastapi import APIRouter
from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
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
            "model": "athena-local-lite",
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
    assert response.json()["service"] == "athena-ai"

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


def test_knowledge_search_endpoint_returns_citations(monkeypatch, tmp_path):
    from src.services.knowledge_repository import project_market_knowledge_from_snapshot

    from fake_aiad import install

    install(monkeypatch)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    snapshot = {
        "items": [
            {
                "id": "news-1",
                "title": "Infosys reports earnings breakout",
                "description": "Strong revenue and margin expansion support a bullish breakout.",
                "source": "Economic Times",
                "publishedAt": "2026-07-01T00:00:00+00:00",
                "signal": "BUY",
                "confidence": 0.86,
                "tickers": ["INFY"],
                "region": "IN",
                "marketCapBucket": "LARGE",
                "macroFactors": ["earnings", "growth"],
                "verification": {"sources": ["Economic Times", "Moneycontrol"], "sourceCount": 2, "clusterSize": 2},
                "rankScore": 88.5,
                "whyThisCall": "Revenue growth and expanding margins support a bullish setup.",
                "aiPreview": {"keyTakeaways": ["Revenue up", "Margins expanding"]},
            }
        ],
        "fetched_at": "2026-07-01T00:00:00+00:00",
    }
    project_market_knowledge_from_snapshot(snapshot)

    app = create_app()
    client = TestClient(app)

    response = client.get("/knowledge/search?q=earnings breakout&symbol=INFY&limit=3")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] >= 1
    assert body["results"][0]["symbol"] == "INFY"
    assert body["results"][0]["citations"]
    assert body["results"][0]["confidence"] >= 0


def test_ai_status_reports_aiad_and_mia_runs_no_model(monkeypatch):
    from src.services import ai_gateway

    monkeypatch.setattr(ai_gateway, "status", lambda: {"available": True, "provider": "AIAD",
                                                       "capabilities": ["text/generate"], "local_only": True})
    client = TestClient(create_app())
    body = client.get("/ai/status").json()
    assert body["provider"] == "AIAD" and body["local_only"] is True and "usage" in body
    for retired in ("/ai/llm-status", "/ai/gpu-stats", "/ai/usage", "/ai/metrics", "/capabilities"):
        assert client.get(retired).status_code == 404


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
            "supportedModels": ["athena-local-lite"],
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
    from src.controllers import knowledge_controller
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
            "supportedModels": ["athena-local-lite"],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        }

    def fake_start_news_refresh():
        captured["refresh_started"] = True
        return True

    monkeypatch.setattr(news_controller, "list_news", fake_list_news)
    monkeypatch.setattr(knowledge_controller, "start_news_refresh", fake_start_news_refresh)

    app = create_app()
    client = TestClient(app)

    response = client.get("/news?refresh=true")
    assert response.status_code == 200
    assert captured["refresh_started"] is True
    assert captured["force"] is False


def test_news_detail_endpoint_contract(monkeypatch):
    from src.controllers import news_controller

    base = _sample_news_item(item_id="raw-detail")

    def fake_get_news_item(item_id: str, force: bool):
        if item_id != "raw-detail":
            return None
        detail = dict(base)
        detail["aiAnalysis"] = {
            "model": "athena-local-lite",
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
            "localModel": "athena-local-lite",
            "supportedModels": ["athena-local-lite"],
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

    ok = client.get("/news/raw-detail?ai_model=athena-local-lite")  # T-177: old clients' ai_model is ignored, not 422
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
        lambda: {
            "summary": {"bias": "Bullish", "tracked": 1, "buy": 1, "sell": 0, "hold": 0},
            "signalDistribution": {"BUY": 1},
            "positions": [
                {
                    "id": "p1",
                    "instrument": "Sample",
                    "rank": 90.0,
                    "signal": "BUY",
                    "confidence": 0.82,
                    "risk": "moderate",
                    "financialImpact": "Signal=BUY",
                }
            ],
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
                "service": "athena-ai",
                "port": 8000,
                "scheduler": "Enabled (15m)",
                "gpu": "Unavailable (cpu)",
                "npu": "Unavailable (unknown)",
                "dbSizeBytes": 0,
            },
            "supportedModels": ["athena-local-lite"],
            "settings": [{"key": "Service", "value": "athena-ai"}],
            "fetchedAt": "2026-07-01T00:00:00+00:00",
        },
    )

    app = create_app()
    client = TestClient(app)

    for route in ("/ledger-maintenance", "/orders", "/portfolio", "/audit", "/settings"):
        response = client.get(route)
        assert response.status_code == 200


def test_wealth_backtest_calibration_endpoint_contract(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "calibrate_runtime_params",
        lambda symbol, start_date, end_date, config, profile="default", regime=None, activate=True: {
            "symbol": symbol,
            "startDate": start_date,
            "endDate": end_date,
            "profile": profile,
            "regime": regime or "GLOBAL",
            "trialCount": 4,
            "bestScore": 8.25,
            "bestMetrics": {
                "win_rate": 0.6,
                "avg_actionable_return_pct": 2.1,
            },
            "params": {
                "buy_score_threshold": 0.65,
                "breakout_volume_floor": 1.3,
            },
            "updatedAt": "2026-07-01T00:00:00+00:00",
            "isActive": activate,
        },
    )

    app = create_app()
    client = TestClient(app)

    response = client.post(
        "/wealth/backtest/calibrate",
        json={
            "symbol": "reliance",
            "start_date": "2025-01-01",
            "end_date": "2025-04-30",
            "config": {"buy_score_thresholds": [0.65, 0.85]},
            "profile": "swing-bull",
            "regime": "TRENDING_LOW",
            "activate": True,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "RELIANCE"
    assert body["profile"] == "swing-bull"
    assert body["regime"] == "TRENDING_LOW"
    assert body["trialCount"] == 4
    assert body["params"]["buy_score_threshold"] == 0.65


def test_wealth_backtest_calibration_endpoint_surfaces_service_errors(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "calibrate_runtime_params",
        lambda *_args, **_kwargs: {"error": "Calibration failed"},
    )

    app = create_app()
    client = TestClient(app)

    response = client.post(
        "/wealth/backtest/calibrate",
        json={
            "symbol": "reliance",
            "start_date": "2025-01-01",
            "end_date": "2025-04-30",
            "config": {},
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Calibration failed"


def test_wealth_current_calibration_profile_endpoint_contract(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "get_runtime_param_profile",
        lambda profile=None, regime=None, force_refresh=False: {
            "profile": "swing-bull",
            "regime": regime or "TRENDING_LOW",
            "params": {"buy_score_threshold": 0.65},
            "source": "calibration:RELIANCE:2025-01-01:2025-04-30",
            "updatedAt": "2026-07-01T00:00:00+00:00",
            "isDefault": False,
            "isActive": True,
            "historyCount": 3,
        },
    )

    app = create_app()
    client = TestClient(app)

    response = client.get("/wealth/backtest/calibration/current?regime=TRENDING_LOW")

    assert response.status_code == 200
    body = response.json()
    assert body["profile"] == "swing-bull"
    assert body["regime"] == "TRENDING_LOW"
    assert body["params"]["buy_score_threshold"] == 0.65
    assert body["isDefault"] is False


def test_wealth_calibration_profiles_endpoint_contract(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "list_runtime_profiles",
        lambda: [
            {
                "profile": "swing-bull",
                "regime": "TRENDING_LOW",
                "params": {"buy_score_threshold": 0.65},
                "source": "calibration:RELIANCE:2025-01-01:2025-04-30",
                "updatedAt": "2026-07-01T00:00:00+00:00",
                "isDefault": False,
                "isActive": True,
                "historyCount": 3,
            }
        ],
    )

    app = create_app()
    client = TestClient(app)

    response = client.get("/wealth/backtest/calibration/profiles")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["items"][0]["profile"] == "swing-bull"
    assert body["items"][0]["regime"] == "TRENDING_LOW"


def test_wealth_activate_calibration_profile_endpoint_contract(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "activate_runtime_profile",
        lambda profile: {
            "profile": profile,
            "regime": "GLOBAL",
            "params": {"buy_score_threshold": 0.7},
            "source": "manual",
            "updatedAt": "2026-07-01T00:00:00+00:00",
            "isDefault": False,
            "isActive": True,
            "historyCount": 2,
        },
    )

    app = create_app()
    client = TestClient(app)

    response = client.post("/wealth/backtest/calibration/profiles/profile-b/activate")

    assert response.status_code == 200
    body = response.json()
    assert body["profile"] == "profile-b"
    assert body["isActive"] is True


def test_wealth_activate_calibration_profile_endpoint_missing_profile(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "activate_runtime_profile",
        lambda _profile: {"error": "Calibration profile missing not found"},
    )

    app = create_app()
    client = TestClient(app)

    response = client.post("/wealth/backtest/calibration/profiles/missing/activate")

    assert response.status_code == 404
    assert response.json()["detail"] == "Calibration profile missing not found"


def test_wealth_calibration_history_endpoint_contract(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "list_runtime_param_history",
        lambda limit=10: [
            {
                "id": 7,
                "profile": "swing-bull",
                "regime": "TRENDING_LOW",
                "params": {"buy_score_threshold": 0.65},
                "source": "calibration:RELIANCE:2025-01-01:2025-04-30",
                "symbol": "RELIANCE",
                "startDate": "2025-01-01",
                "endDate": "2025-04-30",
                "trialCount": 4,
                "bestScore": 8.25,
                "bestMetrics": {"win_rate": 0.6},
                "restoredFromHistoryId": None,
                "createdAt": "2026-07-01T00:00:00+00:00",
            }
        ],
    )

    app = create_app()
    client = TestClient(app)

    response = client.get("/wealth/backtest/calibration/history?limit=5")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["items"][0]["symbol"] == "RELIANCE"
    assert body["items"][0]["regime"] == "TRENDING_LOW"
    assert body["items"][0]["trialCount"] == 4


def test_wealth_calibration_restore_endpoint_contract(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "restore_runtime_params_from_history",
        lambda history_id: {
            "historyId": history_id,
            "profile": "swing-bull",
            "regime": "TRENDING_LOW",
            "params": {"buy_score_threshold": 0.65},
            "source": f"restore:history:{history_id}",
            "updatedAt": "2026-07-01T00:00:00+00:00",
            "isActive": True,
        },
    )

    app = create_app()
    client = TestClient(app)

    response = client.post("/wealth/backtest/calibration/history/7/restore")

    assert response.status_code == 200
    body = response.json()
    assert body["historyId"] == 7
    assert body["regime"] == "TRENDING_LOW"
    assert body["source"] == "restore:history:7"
    assert body["params"]["buy_score_threshold"] == 0.65


def test_wealth_calibration_restore_endpoint_missing_history(monkeypatch):
    from src.services import signal_calibration_service

    monkeypatch.setattr(
        signal_calibration_service,
        "restore_runtime_params_from_history",
        lambda _history_id: {"error": "Calibration history item 999 not found"},
    )

    app = create_app()
    client = TestClient(app)

    response = client.post("/wealth/backtest/calibration/history/999/restore")

    assert response.status_code == 404
    assert response.json()["detail"] == "Calibration history item 999 not found"


def test_ticker_scan_run_endpoint_triggers_background_scan(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(
        news_controller,
        "trigger_ticker_scan",
        lambda force_universe_refresh=False, max_symbols=None: {
            "accepted": True,
            "running": True,
            "message": "Ticker scan started.",
            "symbolsScanned": 0,
            "alertsCreated": 0,
            "durationMs": 0,
            "source": "manual_trigger",
        },
    )

    app = create_app()
    client = TestClient(app)

    response = client.post("/tickers/scan/run?force_universe_refresh=true&max_symbols=25")

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] is True
    assert body["running"] is True
    assert body["source"] == "manual_trigger"


def test_ticker_watchlist_endpoints_contract(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(
        news_controller,
        "list_ticker_watchlist",
        lambda: {
            "items": [
                {
                    "symbol": "INFY",
                    "companyName": "Infosys Limited",
                    "exchange": "NSE",
                    "source": "manual",
                    "createdAt": "2026-07-31T00:00:00+00:00",
                    "updatedAt": "2026-07-31T00:00:00+00:00",
                    "trackedByPortfolio": False,
                }
            ],
            "count": 1,
        },
    )
    monkeypatch.setattr(
        news_controller,
        "add_ticker_watchlist",
        lambda symbol, source="manual": {
            "added": True,
            "removed": False,
            "symbol": symbol,
            "items": [
                {
                    "symbol": symbol,
                    "companyName": "Infosys Limited",
                    "exchange": "NSE",
                    "source": source,
                    "createdAt": "2026-07-31T00:00:00+00:00",
                    "updatedAt": "2026-07-31T00:00:00+00:00",
                    "trackedByPortfolio": False,
                }
            ],
            "count": 1,
        },
    )
    monkeypatch.setattr(
        news_controller,
        "remove_ticker_watchlist",
        lambda symbol: {
            "added": False,
            "removed": True,
            "symbol": symbol,
            "items": [],
            "count": 0,
        },
    )

    app = create_app()
    client = TestClient(app)

    get_res = client.get("/tickers/watchlist")
    post_res = client.post("/tickers/watchlist", json={"symbol": "INFY", "source": "ticker_signal"})
    del_res = client.delete("/tickers/watchlist/INFY")

    assert get_res.status_code == 200
    assert get_res.json()["count"] == 1
    assert post_res.status_code == 200
    assert post_res.json()["added"] is True
    assert post_res.json()["symbol"] == "INFY"
    assert del_res.status_code == 200
    assert del_res.json()["removed"] is True


def test_ticker_opportunities_contract(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(
        news_controller,
        "list_ticker_opportunities",
        lambda account_value, max_positions, min_confidence, exchange="": {
            "items": [
                {
                    "symbol": "INFY",
                    "companyName": "Infosys Limited",
                    "investmentScore": 92.4,
                    "confidence": 84.0,
                    "riskReward": 2.7,
                    "allocatedAmount": 80000.0,
                    "allocationWeightPct": 40.0,
                    "opportunityCostNote": "Top-ranked opportunity.",
                }
            ],
            "capitalPlan": {
                "investableCapital": 170000.0,
                "allocatedCapital": 170000.0,
                "cashReserve": 30000.0,
                "cashReservePct": 15.0,
                "maxPositions": 4,
            },
            "asOf": "2026-07-31T00:00:00+00:00",
            "sourceUniverseCount": 320,
            "candidateCount": 28,
        },
    )

    app = create_app()
    client = TestClient(app)

    response = client.get("/tickers/opportunities?account_value=200000&max_positions=4&min_confidence=60")
    assert response.status_code == 200
    body = response.json()
    assert body["items"][0]["symbol"] == "INFY"
    assert body["capitalPlan"]["cashReservePct"] == 15.0
