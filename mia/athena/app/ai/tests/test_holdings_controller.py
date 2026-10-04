import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.controllers import holdings_controller


class _Facade:
    def __init__(self):
        self.position_override = None

    def sync_symbol(self, symbol, **kwargs):
        return None

    def get_holding_analysis(self, symbol, **kwargs):
        self.position_override = kwargs["position_override"]
        return {"symbol": symbol, "positionIntelligence": {"recommendation": "HOLD"}}


def test_holding_analysis_passes_live_position_context(monkeypatch):
    facade = _Facade()
    monkeypatch.setattr(holdings_controller, "_facade", lambda: facade)

    result = holdings_controller.zerodha_holding_analysis(
        "infy",
        quantity=10,
        avg_price=100,
        ltp=110,
        portfolio_weight_pct=25,
    )

    assert result["symbol"] == "INFY"
    assert facade.position_override == {
        "quantity": 10,
        "avgPrice": 100,
        "ltp": 110,
        "_portfolioWeightPct": 25,
    }
