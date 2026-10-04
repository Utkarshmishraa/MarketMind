import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services.ai_orchestrator import AIOrchestrator  # noqa: E402
from src.services.ai_orchestrator.registry import CAPABILITY_REGISTRY  # noqa: E402


def _insight_card(module_tag: str, detail: dict) -> dict:
    return {
        "id": f"card-{module_tag}",
        "moduleTag": module_tag,
        "title": "Sample insight",
        "summary": "Sample summary",
        "confidence": 0.8,
        "sourceCount": 3,
        "timestamp": "2026-07-01T00:00:00+00:00",
        "detail": detail,
    }


def test_orchestrator_routes_news_consolidate_contract():
    payload = _insight_card(
        "news",
        {
            "ticker": "NIFTY50",
            "sentiment": "neutral",
            "keyDrivers": ["driver"],
            "riskFlags": ["risk"],
        },
    )
    out = AIOrchestrator.handle("news_consolidate", payload)
    assert out["moduleTag"] == "news"


def test_orchestrator_routes_news_deep_dive_contract():
    payload = {
        "ticker": "NIFTY50",
        "thesis": "text",
        "sentiment": "neutral",
        "confidence": 0.7,
        "keyDrivers": ["k1"],
        "riskFlags": ["r1"],
        "correlatedHeadlines": ["h1"],
        "technicalSummary": "flat",
        "generatedAt": "2026-07-01T00:00:00+00:00",
    }
    out = AIOrchestrator.handle("news_deep_dive", payload)
    assert out["ticker"] == "NIFTY50"


def test_orchestrator_routes_finance_allocation_contract():
    payload = {
        "accountId": "acc-1",
        "salaryAmount": 100000.0,
        "currency": "INR",
        "buckets": [
            {"bucket": "essentials", "amount": 40000.0, "ratio": 0.4},
            {"bucket": "emergency_fund", "amount": 20000.0, "ratio": 0.2},
            {"bucket": "investment", "amount": 30000.0, "ratio": 0.3},
            {"bucket": "buffer", "amount": 10000.0, "ratio": 0.1},
        ],
        "explanationCard": _insight_card(
            "finance",
            {
                "accountId": "acc-1",
                "allocationSummary": "rule-based split",
                "forecastWindowDays": 30,
                "forecastDelta": 5000.0,
            },
        ),
    }
    out = AIOrchestrator.handle("finance_allocation_explain", payload)
    assert out["accountId"] == "acc-1"


def test_orchestrator_routes_finance_forecast_contract():
    payload = {
        "currency": "INR",
        "accounts": [
            {
                "accountId": "acc-1",
                "points": [
                    {"date": "2026-07-01", "projectedBalance": 120000.0},
                    {"date": "2026-07-02", "projectedBalance": 121000.0},
                ],
            }
        ],
        "explanationCard": _insight_card(
            "finance",
            {
                "accountId": "acc-1",
                "allocationSummary": "forecast explanation",
                "forecastWindowDays": 30,
                "forecastDelta": 1000.0,
            },
        ),
    }
    out = AIOrchestrator.handle("finance_forecast_explain", payload)
    assert out["currency"] == "INR"


def test_orchestrator_routes_portfolio_analysis_contract():
    payload = {
        "concentrationRisk": "medium",
        "sectorExposure": [{"sector": "BANK", "weight": 0.3}],
        "pnlCommentary": "stable",
        "insights": [
            _insight_card(
                "portfolio",
                {
                    "accountBroker": "zerodha",
                    "concentrationRisk": "medium",
                    "sectorExposureSummary": "bank-heavy",
                    "pnlCommentary": "stable",
                },
            )
        ],
        "generatedAt": "2026-07-01T00:00:00+00:00",
    }
    out = AIOrchestrator.handle("portfolio_analysis", payload)
    assert out["concentrationRisk"] == "medium"


def test_orchestrator_rejects_unknown_intent():
    with pytest.raises(ValueError):
        AIOrchestrator.handle("unknown_intent", {})


def test_orchestrator_exposes_registry_capabilities():
    assert set(AIOrchestrator.capabilities()) == set(CAPABILITY_REGISTRY.keys())
