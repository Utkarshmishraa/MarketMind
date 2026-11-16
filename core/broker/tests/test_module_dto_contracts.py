import sys
from pathlib import Path

import pytest


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.dto.ai_insight_dto import AIInsightCardDTO  # noqa: E402
from src.dto.zerodha_dto import HoldingDTO, PortfolioAnalysisDTO  # noqa: E402


def test_ai_insight_card_contract_news_detail():
    model = AIInsightCardDTO(
        id="card-1",
        moduleTag="news",
        title="title",
        summary="summary",
        confidence=0.75,
        sourceCount=3,
        timestamp="2026-07-01T00:00:00+00:00",
        detail={
            "ticker": "NIFTY50",
            "sentiment": "neutral",
            "keyDrivers": ["k1"],
            "riskFlags": ["r1"],
        },
    )
    assert model.moduleTag == "news"


def test_zerodha_contracts():
    holding = HoldingDTO(
        symbol="INFY",
        quantity=10,
        avgPrice=1400,
        ltp=1500,
        pnl=1000,
        dayChangePct=1.2,
        sector="IT",
    )
    analysis = PortfolioAnalysisDTO(
        concentrationRisk="medium",
        sectorExposure=[{"sector": "IT", "weight": 0.42}],
        pnlCommentary="Stable",
        insights=[
            {
                "id": "card-port-1",
                "moduleTag": "portfolio",
                "title": "Portfolio insight",
                "summary": "Concentration",
                "confidence": 0.8,
                "sourceCount": 1,
                "timestamp": "2026-07-01T00:00:00+00:00",
                "detail": {
                    "accountBroker": "zerodha",
                    "concentrationRisk": "medium",
                    "sectorExposureSummary": "IT heavy",
                    "pnlCommentary": "Stable",
                },
            }
        ],
        generatedAt="2026-07-01T00:00:00+00:00",
    )
    assert holding.symbol == "INFY"
    assert analysis.insights[0].moduleTag == "portfolio"


def test_contract_rejects_invalid_module_tag():
    with pytest.raises(Exception):
        AIInsightCardDTO(
            id="x",
            moduleTag="invalid",
            title="t",
            summary="s",
            confidence=0.5,
            sourceCount=1,
            timestamp="2026-07-01T00:00:00+00:00",
            detail={
                "ticker": "NIFTY50",
                "sentiment": "neutral",
                "keyDrivers": ["k1"],
                "riskFlags": ["r1"],
            },
        )
