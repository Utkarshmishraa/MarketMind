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

    def fake_deep_dive(ticker: str, ai_model: str):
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

    deep_ok = client.get("/stocks/NIFTY50/deep-dive?ai_model=athena-local-lite")
    deep_missing = client.get("/stocks/UNKNOWN/deep-dive")

    assert deep_ok.status_code == 200
    assert deep_ok.json()["ticker"] == "NIFTY50"
    assert deep_missing.status_code == 404


def test_news_list_route_validates_without_ai_model_list(monkeypatch, tmp_path):
    """The News page calls GET /news; T-104 removed `supportedModels` from the payload but the response model
    still required it, so every request failed validation (HTTP 500 without CORS headers -> "Failed to fetch")."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    response = TestClient(create_app()).get(
        "/news?window_hours=72&region=ALL&large_only=false&include_us_macro=true&min_sources=1&offset=0&limit=18")
    assert response.status_code == 200, response.text[:300]
    assert "items" in response.json()
