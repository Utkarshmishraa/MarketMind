from src.services.technical_decision_service import (
    build_position_sizing,
    build_technical_decision_envelope,
)


def _analysis(**overrides):
    payload = {
        "signal": "BREAKOUT",
        "confidence": 0.82,
        "trend": "BULLISH",
        "price": {
            "current": 100.0,
            "pctChange": 4.0,
            "high52w": 100.0,
        },
        "indicators": {
            "atr": 4.0,
            "rsi": 55.0,
            "macd": {"histogram": 2.0},
            "volumeRatio": 2.2,
            "sma20": 92.0,
            "sma50": 85.0,
            "sma200": 70.0,
        },
        "levels": {"support": 75.0, "resistance": 95.0},
        "entryContext": {"status": "confirmed", "reasons": []},
        "breakoutContext": {"multiTimeframeConfirmed": True},
        "scoreComponents": [
            {"factor": "Trend alignment", "rawScore": 0.4},
            {"factor": "MACD momentum", "rawScore": 0.2},
            {"factor": "RSI", "rawScore": -0.1},
        ],
    }
    payload.update(overrides)
    return payload


def test_decision_envelope_builds_explainable_risk_and_levels():
    result = build_technical_decision_envelope(_analysis())

    assert result["scope"] == "technical_trigger_only"
    assert result["confidence"]["value"] == 82
    assert result["confidence"]["isOverallRecommendationConfidence"] is False
    assert sum(item["points"] for item in result["confidence"]["components"]) == 82
    assert result["risk"]["score"] == sum(item["points"] for item in result["risk"]["factors"])
    assert result["levels"]["supports"][0] == {
        "label": "Breakout base",
        "value": 95.0,
        "role": "immediate",
    }
    assert result["plan"]["status"] == "actionable"
    assert len(result["plan"]["targets"]) == 3
    assert all(target["probability"] is None for target in result["plan"]["targets"])
    assert result["plan"]["riskRewardBreakdown"]["referenceEntry"] == 100.0
    assert result["plan"]["riskRewardBreakdown"]["effectiveStop"] == result["plan"]["effectiveStop"]
    assert result["plan"]["riskRewardBreakdown"]["ratio"] == result["plan"]["riskReward"]
    assert len(result["plan"]["entryRationale"]) >= 2
    assert result["investmentReadiness"]["value"] == 11
    assert result["coverage"][1]["displayStatus"] == "Pending data"
    assert result["positionSizing"]["status"] == "requires_inputs"


def test_decision_envelope_withholds_plan_when_entry_is_not_confirmed():
    result = build_technical_decision_envelope(_analysis(
        signal="WATCH",
        entryContext={"status": "blocked", "reasons": ["adverse_day_move"]},
    ))

    assert result["plan"]["status"] == "wait"
    assert result["plan"]["aggressiveEntry"] is None
    assert result["plan"]["targets"] == []
    assert result["plan"]["invalidation"] == ["adverse day move"]


def test_decision_envelope_promotes_measured_research_coverage():
    coverage = [
        {"layer": "Technical", "status": "available", "displayStatus": "Complete", "completion": 100},
        {"layer": "Market context", "status": "available", "displayStatus": "Complete", "completion": 100},
        {"layer": "Sector strength", "status": "partial", "displayStatus": "Partial", "completion": 50},
        {"layer": "Fundamentals", "status": "partial", "displayStatus": "Partial", "completion": 50},
        {"layer": "News", "status": "available", "displayStatus": "Complete", "completion": 100},
        {"layer": "Historical validation", "status": "available", "displayStatus": "Complete", "completion": 100},
    ]
    contexts = {"market": {"label": "Ranging Low", "note": "Measured Nifty regime"}}

    result = build_technical_decision_envelope(_analysis(
        decisionCoverage=coverage,
        decisionEvidence=contexts,
    ))

    assert result["scope"] == "technical_trigger_with_research_evidence"
    assert result["investmentReadiness"]["value"] == 56
    assert result["coverage"][2]["layer"] == "Sector relative strength"
    assert result["coverage"][2]["displayStatus"] == "Partial"
    assert result["evidenceContexts"] == contexts
    assert "coming soon" not in str(result).lower()


def test_position_sizing_respects_risk_budget_and_available_capital():
    envelope = build_technical_decision_envelope(_analysis())

    result = build_position_sizing(envelope, account_value=100_000, risk_percent=1)

    assert result["status"] == "calculated"
    assert result["shares"] == 142
    assert result["positionValue"] == 14_200
    assert result["riskBudget"] == 1_000
    assert result["maxLossAtStop"] == 994


def test_sell_confidence_is_capped_when_confirmation_is_weak():
    result = build_technical_decision_envelope(_analysis(
        signal="SELL",
        trend="SIDEWAYS",
        confidence=0.88,
        indicators={
            "atr": 2.0,
            "rsi": 40.0,
            "macd": {"histogram": -0.2},
            "volumeRatio": 0.8,
            "sma20": 98.0,
            "sma50": 99.0,
            "sma200": 101.0,
        },
        price={
            "current": 100.0,
            "pctChange": -0.4,
            "high52w": 120.0,
        },
        entryContext={"status": "blocked", "reasons": ["momentum_not_confirmed"]},
    ))

    assert result["confidence"]["value"] == 65
