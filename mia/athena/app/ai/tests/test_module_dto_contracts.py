import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.dto.ai_insight_dto import AIInsightCardDTO  # noqa: E402
from src.dto.finance_dto import AllocationRecommendationDTO, ForecastDTO  # noqa: E402
from src.dto.news_consolidated_dto import ConsolidatedNewsCardDTO, StockDeepDiveDTO  # noqa: E402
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


def test_news_consolidated_card_contract():
    model = ConsolidatedNewsCardDTO(
        id="card-news-1",
        moduleTag="news",
        title="Consolidated",
        summary="Summary",
        confidence=0.8,
        sourceCount=4,
        timestamp="2026-07-01T00:00:00+00:00",
        detail={
            "ticker": "NIFTY50",
            "sentiment": "positive",
            "keyDrivers": ["earnings"],
            "riskFlags": ["volatility"],
        },
    )
    assert model.detail.ticker == "NIFTY50"


def test_stock_deep_dive_contract():
    model = StockDeepDiveDTO(
        ticker="NIFTY50",
        thesis="thesis",
        sentiment="neutral",
        confidence=0.7,
        storyCount=2,
        keyDrivers=["k1"],
        riskFlags=["r1"],
        correlatedHeadlines=["h1"],
        technicalSummary="flat",
        generatedAt="2026-07-01T00:00:00+00:00",
    )
    assert model.ticker == "NIFTY50"
    assert model.storyCount == 2


def test_finance_contracts_allocation_and_forecast():
    allocation = AllocationRecommendationDTO(
        accountId="acc-1",
        salaryAmount=100000,
        currency="INR",
        buckets=[
            {"bucket": "essentials", "amount": 40000, "ratio": 0.4},
            {"bucket": "emergency_fund", "amount": 20000, "ratio": 0.2},
            {"bucket": "investment", "amount": 30000, "ratio": 0.3},
            {"bucket": "buffer", "amount": 10000, "ratio": 0.1},
        ],
        explanationCard={
            "id": "card-fin-1",
            "moduleTag": "finance",
            "title": "Allocation explanation",
            "summary": "Rule based",
            "confidence": 0.9,
            "sourceCount": 1,
            "timestamp": "2026-07-01T00:00:00+00:00",
            "detail": {
                "accountId": "acc-1",
                "allocationSummary": "rule split",
                "forecastWindowDays": 30,
                "forecastDelta": 1000,
            },
        },
    )
    forecast = ForecastDTO(
        currency="INR",
        accounts=[{"accountId": "acc-1", "points": [{"date": "2026-07-01", "projectedBalance": 120000}]}],
        explanationCard={
            "id": "card-fin-2",
            "moduleTag": "finance",
            "title": "Forecast explanation",
            "summary": "Trend based",
            "confidence": 0.85,
            "sourceCount": 1,
            "timestamp": "2026-07-01T00:00:00+00:00",
            "detail": {
                "accountId": "acc-1",
                "allocationSummary": "trend",
                "forecastWindowDays": 30,
                "forecastDelta": 1200,
            },
        },
    )
    assert allocation.currency == "INR"
    assert forecast.accounts[0].accountId == "acc-1"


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
