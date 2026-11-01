import sys
from pathlib import Path
import json

from fastapi.testclient import TestClient


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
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
        lambda portfolio_id="utkarsh": (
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
    analysis = client.get("/zerodha/portfolio-analysis?ai_model=server-local-lite")

    assert holdings.status_code == 200
    assert analysis.status_code == 200
    assert holdings.json()[0]["symbol"] == "INFY"
    assert holdings.json()[0]["exchange"] == "NSE"
    assert holdings.json()[0]["instrumentToken"] == 12345
    assert analysis.json()["concentrationRisk"] == "medium"


def test_t2602_the_orphaned_holdings_analysis_routes_are_gone():
    """T-2602 (owner 1 Nov): POST /zerodha/portfolio/insights and GET /zerodha/holdings/{symbol}/analysis had no
    caller; they are deleted with portfolio_decision_service. Old code: both answered."""
    paths = {getattr(r, "path", "") for r in create_app().routes}
    assert "/zerodha/portfolio/insights" not in paths
    assert "/zerodha/holdings/{symbol}/analysis" not in paths
    client = TestClient(create_app())
    assert client.post("/zerodha/portfolio/insights", json={"holdings": []}).status_code in (404, 405)
    assert client.get("/zerodha/holdings/SBIN/analysis").status_code in (404, 405)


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
    analysis = client.get("/zerodha/portfolio-analysis?ai_model=server-local-lite")

    assert holdings.status_code == 200
    assert holdings.json()[0]["symbol"] == "SHIPWAVES"
    assert analysis.status_code == 200
    assert analysis.json()["concentrationRisk"] in {"high", "medium", "low"}
