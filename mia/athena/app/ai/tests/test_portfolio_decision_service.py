from src.services import portfolio_decision_service


def _decision(recommendation: str = "HOLD") -> dict:
    return {
        "positionIntelligence": {
            "recommendation": recommendation,
            "recommendationLabel": recommendation.title(),
            "recommendationColor": "#ffd700",
            "suggestedAction": "Review the position.",
            "confidence": 68,
            "confidenceScope": "available_evidence_only",
            "reasons": ["Trend remains intact."],
            "position": {"avgPrice": 100, "ltp": 110, "qty": 10},
            "healthScores": {"overall": 64},
            "evidenceCoverage": [{"layer": "Technical", "completion": 100}],
            "investmentReadiness": {"value": 29, "isRecommendationConfidence": False},
            "targets": [],
        }
    }


def test_portfolio_decisions_use_supplied_position_context(monkeypatch):
    calls = []

    def fake_analysis(symbol, **kwargs):
        calls.append((symbol, kwargs["position_override"]))
        return _decision()

    monkeypatch.setattr(portfolio_decision_service, "get_holding_analysis", fake_analysis)

    result = portfolio_decision_service.build_portfolio_holding_decisions([
        {
            "symbol": "INFY",
            "qty": 10,
            "avgCost": 100,
            "ltp": 110,
            "curVal": 1100,
            "invested": 1000,
        }
    ])

    assert calls == [(
        "INFY",
        {"quantity": 10, "avgPrice": 100, "ltp": 110, "_portfolioWeightPct": 100.0},
    )]
    assert result["holdingDecisions"][0]["recommendation"] == "HOLD"
    assert result["holdingDecisions"][0]["confidenceScope"] == "available_evidence_only"
    assert result["decisionSummary"]["averageReadiness"] == 29
    assert result["decisionSummary"]["isRecommendationConfidence"] is False


def test_portfolio_decisions_surface_per_symbol_failures(monkeypatch):
    def fake_analysis(symbol, **kwargs):
        if symbol == "BROKEN":
            raise RuntimeError("market source offline")
        return _decision("EXIT")

    monkeypatch.setattr(portfolio_decision_service, "get_holding_analysis", fake_analysis)

    result = portfolio_decision_service.build_portfolio_holding_decisions([
        {"symbol": "BROKEN", "qty": 1, "avgCost": 10, "ltp": 3},
        {"symbol": "LIVE", "qty": 1, "avgCost": 10, "ltp": 8},
    ])

    assert result["holdingDecisions"][0]["status"] == "unavailable"
    assert result["holdingDecisions"][1]["recommendation"] == "EXIT"
    assert result["decisionSummary"]["analyzed"] == 1
    assert result["decisionSummary"]["unavailable"] == 1
    assert result["decisionSummary"]["urgentReview"] == 1


def test_portfolio_insights_contract_includes_current_decisions(monkeypatch):
    from src.controllers import news_controller

    monkeypatch.setattr(news_controller, "_fetch_yf_info", lambda *args: {})
    monkeypatch.setattr(
        news_controller,
        "build_portfolio_holding_decisions",
        lambda holdings: {
            "holdingDecisions": [{"symbol": "INFY", "status": "available", "recommendation": "HOLD"}],
            "decisionSummary": {
                "analyzed": 1,
                "unavailable": 0,
                "urgentReview": 0,
                "averageReadiness": 29,
                "averageHealth": 64,
                "scope": "available_evidence_only",
                "isRecommendationConfidence": False,
            },
        },
    )

    result = news_controller.portfolio_insights({
        "holdings": [{"symbol": "INFY", "quantity": 1, "invested": 100, "curVal": 110, "ltp": 110}]
    })

    assert result["holdingDecisions"][0]["recommendation"] == "HOLD"
    assert result["decisionSummary"]["scope"] == "available_evidence_only"
    assert result["decisionSummary"]["isRecommendationConfidence"] is False
