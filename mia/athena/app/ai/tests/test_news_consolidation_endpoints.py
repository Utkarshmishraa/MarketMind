import sys
from pathlib import Path

from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.app_factory import create_app  # noqa: E402


def test_news_consolidated_and_deep_dive_contracts(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(
        news_controller.NewsConsolidationService,
        "consolidated_cards",
        lambda **_kwargs: [
            {
                "id": "consolidated-nifty50",
                "moduleTag": "news",
                "title": "NIFTY50 consolidated card",
                "summary": "2 related stories consolidated.",
                "confidence": 0.78,
                "sourceCount": 3,
                "timestamp": "2026-07-01T00:00:00+00:00",
                "detail": {
                    "ticker": "NIFTY50",
                    "sentiment": "neutral",
                    "keyDrivers": ["rate-cycle"],
                    "riskFlags": ["market-swing"],
                },
            }
        ],
    )

    def fake_deep_dive(ticker: str):
        if ticker.upper() != "NIFTY50":
            raise ValueError("Ticker not found in current live cache")
        return {
            "ticker": "NIFTY50",
            "thesis": "Deep dive thesis",
            "sentiment": "neutral",
            "confidence": 0.74,
            "keyDrivers": ["rate-cycle"],
            "riskFlags": ["market-swing"],
            "correlatedHeadlines": ["h1", "h2"],
            "technicalSummary": "Heuristic summary",
            "generatedAt": "2026-07-01T00:00:00+00:00",
        }

    monkeypatch.setattr(news_controller.NewsConsolidationService, "stock_deep_dive", fake_deep_dive)

    app = create_app()
    client = TestClient(app)

    consolidated = client.get("/news/consolidated?region=IN&large_only=1&include_us_macro=1&min_sources=2")
    assert consolidated.status_code == 200
    body = consolidated.json()
    assert isinstance(body, list)
    assert body[0]["moduleTag"] == "news"
    assert body[0]["detail"]["ticker"] == "NIFTY50"

    deep_ok = client.get("/stocks/NIFTY50/deep-dive?ai_model=athena-local-lite")  # T-177: ignored, not 422
    deep_missing = client.get("/stocks/UNKNOWN/deep-dive")

    assert deep_ok.status_code == 200
    assert deep_ok.json()["ticker"] == "NIFTY50"
    assert deep_missing.status_code == 404


def test_news_list_route_validates_without_ai_model_list(monkeypatch, tmp_path):
    """The News page calls GET /news; T-104 removed `supportedModels` from the payload but the response model
    still required it, so every request failed validation (HTTP 500 without CORS headers -> "Failed to fetch")."""
    from src.controllers import knowledge_controller
    from src.services import market_feed

    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    # T-160: an empty cache makes GET /news start a real network refresh thread that outlived this test and
    # published another test's snapshot into its event log. This contract test needs no refresh at all.
    # knowledge_controller imported start_news_refresh by name, so patch both bindings.
    monkeypatch.setattr(market_feed, "start_news_refresh", lambda: False)
    monkeypatch.setattr(knowledge_controller, "start_news_refresh", lambda: False)
    with TestClient(create_app()) as client:
        response = client.get(
            "/news?window_hours=72&region=ALL&large_only=false&include_us_macro=true&min_sources=1&offset=0&limit=18")
    assert response.status_code == 200, response.text[:300]
    assert "items" in response.json()


def test_news_list_skips_a_malformed_story_instead_of_failing(monkeypatch):
    """T-175 (RTX: GET /news 500): one SIMULATED story missing required fields is skipped and counted."""
    from src.controllers import knowledge_controller

    good = {"id": "ok", "title": "SIMULATED", "description": "", "source": "S", "publishedAt": "2026-10-05T00:00:00Z",
            "signal": "WATCH", "confidence": None, "tickers": [], "region": "IN", "marketCapBucket": "LARGE",
            "sectors": [], "macroFactors": [], "rankScore": 1.0, "whyThisCall": "",
            "verification": {"verified": False, "sources": [], "sourceCount": 1, "clusterSize": 1},
            "aiPreview": {"model": "none", "runId": "", "keyTakeaways": []}}
    bad = {**good, "id": "broken", "rankScore": None, "aiPreview": None}
    payload = {"items": [good, bad], "total": 2, "fetchedAt": None,
               "page": {"offset": 0, "limit": 18, "returned": 2, "hasMore": False, "nextOffset": None},
               "marketMood": {"bias": "Neutral", "topFactors": []},
               "ingestion": {"sourceCount": 1, "totalRawFetched": 2, "dedupeMode": "x", "errors": []}}
    monkeypatch.setattr(knowledge_controller, "_facade", lambda: type("F", (), {"list_news": staticmethod(lambda **_k: payload)}))
    with TestClient(create_app()) as client:
        response = client.get("/news?min_sources=1")
    assert response.status_code == 200, response.text[:300]
    body = response.json()
    assert [i["id"] for i in body["items"]] == ["ok"] and body["skippedInvalid"] == 1
