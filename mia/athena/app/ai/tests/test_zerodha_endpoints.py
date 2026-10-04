import sys
from pathlib import Path
import json

from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.app_factory import create_app  # noqa: E402


def test_zerodha_endpoints_contracts(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(
        news_controller,
        "get_holdings_readonly",
        lambda **kw: (
            [
                {
                    "symbol": "INFY",
                    "quantity": 10,
                    "avgPrice": 1400,
                    "ltp": 1500,
                    "pnl": 1000,
                    "dayChangePct": 1.2,
                    "sector": "IT",
                    "exchange": "NSE",
                    "instrumentToken": 12345,
                    "companyName": "Infosys Limited",
                }
            ],
            "live",
            False,
        ),
    )
    monkeypatch.setattr(
        news_controller,
        "get_portfolio_analysis",
        lambda ai_model, portfolio_id="utkarsh": (
            {
                "concentrationRisk": "medium",
                "sectorExposure": [{"sector": "IT", "weight": 0.42}],
                "pnlCommentary": "Stable with moderate concentration.",
                "insights": [
                    {
                        "id": "portfolio-INFY",
                        "moduleTag": "portfolio",
                        "title": "INFY insight",
                        "summary": "PnL healthy",
                        "confidence": 0.8,
                        "sourceCount": 1,
                        "timestamp": "2026-07-01T00:00:00+00:00",
                        "detail": {
                            "accountBroker": "zerodha",
                            "concentrationRisk": "medium",
                            "sectorExposureSummary": "IT heavy",
                            "pnlCommentary": "Positive trend",
                        },
                    }
                ],
                "generatedAt": "2026-07-01T00:00:00+00:00",
            },
            False,
        ),
    )

    app = create_app()
    client = TestClient(app)

    holdings = client.get("/zerodha/holdings")
    analysis = client.get("/zerodha/portfolio-analysis?ai_model=athena-local-lite")

    assert holdings.status_code == 200
    assert analysis.status_code == 200
    assert holdings.json()[0]["symbol"] == "INFY"
    assert holdings.json()[0]["exchange"] == "NSE"
    assert holdings.json()[0]["instrumentToken"] == 12345
    assert analysis.json()["concentrationRisk"] == "medium"


def test_zerodha_holding_analysis_forwards_hints(monkeypatch):
    from src.controllers import news_controller

    captured = {}

    def _fake_get_holding_analysis(symbol, exchange_hint="", instrument_token=None, display_name="", position_override=None):
        captured["symbol"] = symbol
        captured["exchange_hint"] = exchange_hint
        captured["instrument_token"] = instrument_token
        captured["display_name"] = display_name
        return {"symbol": symbol, "candles": [], "summary": {}, "strategies": [], "srLevels": [], "peers": []}

    monkeypatch.setattr(news_controller, "get_holding_analysis", _fake_get_holding_analysis)

    app = create_app()
    client = TestClient(app)

    response = client.get("/zerodha/holdings/SBIFUNDS/analysis?exchange=BSE&instrument_token=98765&name=SBI%20Funds%20Management")

    assert response.status_code == 200
    assert captured == {
        "symbol": "SBIFUNDS",
        "exchange_hint": "BSE",
        "instrument_token": 98765,
        "display_name": "SBI Funds Management",
    }


def test_zerodha_endpoints_service_unavailable(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(news_controller, "get_holdings_readonly", lambda **kw: (_ for _ in ()).throw(ValueError("Zerodha credentials are not configured")))

    app = create_app()
    client = TestClient(app)

    response = client.get("/zerodha/holdings")
    assert response.status_code == 503


def test_zerodha_holdings_snapshot_fallback(monkeypatch, tmp_path):
    from src.controllers import news_controller

    snapshot = tmp_path / "holdings_snapshot.json"
    snapshot.write_text(
        json.dumps(
            {
                "generatedAt": "2026-07-01T21:33:03+05:30",
                "source": "live-session",
                "holdings": [
                    {
                        "symbol": "SHIPWAVES",
                        "quantity": 20000,
                        "avgPrice": 12,
                        "ltp": 3.53,
                        "pnl": -169400,
                        "dayChangePct": -1.94,
                        "sector": "Unknown",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ZERODHA_SNAPSHOT_PATH", str(snapshot))
    monkeypatch.delenv("ZERODHA_API_KEY", raising=False)
    monkeypatch.delenv("ZERODHA_ACCESS_TOKEN", raising=False)

    app = create_app()
    client = TestClient(app)

    holdings = client.get("/zerodha/holdings")
    analysis = client.get("/zerodha/portfolio-analysis?ai_model=athena-local-lite")

    assert holdings.status_code == 200
    assert holdings.json()[0]["symbol"] == "SHIPWAVES"
    assert analysis.status_code == 200
    assert analysis.json()["concentrationRisk"] in {"high", "medium", "low"}
