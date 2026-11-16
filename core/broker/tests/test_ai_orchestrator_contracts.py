import sys
from pathlib import Path

import pytest


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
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
