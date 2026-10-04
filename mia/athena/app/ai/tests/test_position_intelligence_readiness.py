from src.services.position_intelligence import build_position_intelligence


def test_position_intelligence_separates_confidence_from_evidence_readiness():
    candles = [
        {"close": 80 + index, "volume": 1_000 + index * 10}
        for index in range(25)
    ]
    result = build_position_intelligence(
        symbol="TEST",
        summary={
            "lastClose": 104,
            "high52w": 120,
            "low52w": 60,
            "supertrend": "bullish",
            "atr": 3,
            "ema9": 103,
            "ema21": 100,
            "ema50": 92,
            "ema200": 80,
            "currentRsi": 58,
            "currentMacdHist": 1.2,
            "drawdownFromHighPct": -13.3,
        },
        strategies=[],
        sr_levels=[{"price": 96, "type": "support"}, {"price": 112, "type": "resistance"}],
        peers=[],
        candles=candles,
        position={"avgPrice": 90, "quantity": 10, "ltp": 104},
        fundamentals=None,
    )

    assert result["confidenceScope"] == "available_evidence_only"
    assert result["investmentReadiness"]["value"] == 20
    assert result["investmentReadiness"]["isRecommendationConfidence"] is False
    assert result["signalProfile"]["signalVersion"] == "position-intelligence-v1"
    assert result["signalProfile"]["timeHorizon"] in {"swing", "positional", "long_term"}
    assert len(result["signalProfile"]["supportingIndicators"]) > 0
    assert result["evidenceCoverage"][1]["displayStatus"] == "Complete"
    assert result["evidenceCoverage"][2]["displayStatus"] == "Pending data"
    assert result["scenarioCalibration"]["status"] == "not_calibrated"


def test_rotate_decision_does_not_offer_add_zone_or_speculative_upside():
    candles = [
        {"close": 10 - index * 0.25, "volume": 1_000}
        for index in range(25)
    ]
    result = build_position_intelligence(
        symbol="BROKEN",
        summary={
            "lastClose": 4,
            "high52w": 16,
            "low52w": 3.5,
            "supertrend": "bearish",
            "atr": 0.3,
            "ema9": 4.5,
            "ema21": 5,
            "ema50": 7,
            "ema200": 12,
            "currentRsi": 35,
            "currentMacdHist": -0.8,
            "drawdownFromHighPct": -75,
        },
        strategies=[],
        sr_levels=[{"price": 3.6, "type": "support"}, {"price": 5, "type": "resistance"}],
        peers=[],
        candles=candles,
        position={"avgPrice": 15, "quantity": 100, "ltp": 4},
        fundamentals=None,
    )

    assert result["recommendation"] in {"EXIT", "ROTATE"}
    assert result["actionLevel"] == 4
    assert result["addMoreZone"] is None
    assert result["targets"] == []
    assert result["riskReward"] is None


def test_position_intelligence_marks_not_held_context_without_held_only_copy():
    candles = [
        {"close": 100 + index * 0.6, "volume": 1_500 + index * 20}
        for index in range(30)
    ]
    result = build_position_intelligence(
        symbol="NOTHELD",
        summary={
            "lastClose": 118,
            "high52w": 124,
            "low52w": 72,
            "supertrend": "bullish",
            "atr": 2.8,
            "ema9": 117,
            "ema21": 114,
            "ema50": 106,
            "ema200": 90,
            "currentRsi": 63,
            "currentMacdHist": 1.0,
            "drawdownFromHighPct": -4.8,
        },
        strategies=[],
        sr_levels=[{"price": 112, "type": "support"}, {"price": 121, "type": "resistance"}],
        peers=[],
        candles=candles,
        position=None,
        fundamentals=None,
    )

    assert result["hasActivePosition"] is False
    assert result["positionContext"] == "not_held"
    assert result["position"] is None
    assert result["suggestedAction"] != "Wait — no action needed"
