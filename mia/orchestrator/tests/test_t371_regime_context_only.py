from dataclasses import replace
from datetime import datetime, timezone

from orchestrator.contracts import MarketRegime
from orchestrator.direction import determine_direction
from orchestrator.forecast import ForecastEngine, SetupState
from orchestrator.regime import RegimeEvidence
from orchestrator.risk import RiskEngine
from orchestrator.tests.test_risk_entry_evidence import clean_day, context


NOW = datetime(2026, 10, 13, 5, 0, tzinfo=timezone.utc)


def _regime(label: MarketRegime, confidence: str) -> RegimeEvidence:
    return RegimeEvidence(
        timestamp=NOW,
        regime=label,
        confidence=confidence,
        trend_score=4,
        volatility_category="HIGH" if label is MarketRegime.HIGH_VOLATILITY else "NORMAL",
        ema_alignment="BULLISH",
        supertrend_signal="BULLISH",
        price_vs_vwap="ABOVE",
        rsi_zone="BULLISH",
        breadth_signal="BULLISH",
        reasons=[],
        conflicts=[],
    )


def _direction(regime: RegimeEvidence):
    return determine_direction(
        regime_evidence=regime,
        close=25_000,
        vwap=24_900,
        ema_20=24_950,
        supertrend_direction=1,
        rsi=60,
        breadth_signal="BULLISH",
        provider_agreement=True,
        timestamp=NOW,
    )


def test_regime_label_and_classifier_confidence_do_not_change_direction():
    baseline = _direction(_regime(MarketRegime.TRENDING_BULLISH, "STRONG"))
    contextual = _direction(_regime(MarketRegime.RANGE_BOUND, "WEAK"))

    assert contextual.bias == baseline.bias
    assert contextual.strength == baseline.strength
    assert contextual.data_confidence == baseline.data_confidence
    assert contextual.contributing_factors == baseline.contributing_factors
    assert contextual.block_reasons == baseline.block_reasons


def test_regime_label_and_classifier_confidence_do_not_change_risk_verdict():
    baseline = clean_day(RiskEngine()).evaluate(context())
    for regime, confidence in (("RANGE_BOUND", "WEAK"), ("LOW_VOLATILITY", "WEAK"),
                               ("HIGH_VOLATILITY", "STRONG"), ("UNCERTAIN", "WEAK")):
        changed = clean_day(RiskEngine()).evaluate(
            replace(context(), regime=regime, regime_confidence=confidence)
        )
        assert changed.decision == baseline.decision
        assert changed.blocks == baseline.blocks
        assert changed.warnings == baseline.warnings


def test_regime_label_does_not_suppress_a_directionally_supported_watch():
    forecast = ForecastEngine().evaluate(
        close=25_000,
        direction_bias="CE_BIAS",
        direction_strength="STRONG",
        regime="RANGE_BOUND",
        data_confidence="HIGH",
        vwap=None,
        ema_20=24_950,
        atr=40,
        support=24_900,
        resistance=25_050,
        breadth_signal="BULLISH",
        provider_agreement=True,
        now=NOW,
    )

    assert forecast.status is SetupState.WATCH_CE
    assert forecast.data_confidence == "HIGH"


def test_regime_change_does_not_invalidate_an_existing_watch():
    engine = ForecastEngine()
    initial = engine.evaluate(
        close=25_000,
        direction_bias="CE_BIAS",
        direction_strength="STRONG",
        regime="TRENDING_BULLISH",
        data_confidence="HIGH",
        vwap=None,
        ema_20=24_950,
        atr=40,
        support=24_900,
        resistance=25_050,
        breadth_signal="BULLISH",
        provider_agreement=True,
        now=NOW,
    )
    changed = engine.evaluate(
        close=25_000,
        direction_bias="CE_BIAS",
        direction_strength="STRONG",
        regime="RANGE_BOUND",
        data_confidence="HIGH",
        vwap=None,
        ema_20=24_950,
        atr=40,
        support=24_900,
        resistance=25_050,
        breadth_signal="BULLISH",
        provider_agreement=True,
        now=NOW.replace(minute=1),
    )

    assert initial.status is SetupState.WATCH_CE
    assert changed.status is SetupState.WATCH_CE
    assert changed.market_regime == "RANGE_BOUND"
