from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from orchestrator.contracts import DirectionBias, MarketRegime
from orchestrator.regime import RegimeEvidence


@dataclass(frozen=True)
class DirectionEvidence:
    timestamp: datetime
    instrument: str
    bias: DirectionBias
    strength: str
    data_confidence: str
    contributing_factors: list[str]
    opposing_factors: list[str]
    regime: str
    reasons: list[str]
    block_reasons: list[str]
    # T-364 (D-002): evidence that could not be computed, stated explicitly (never scored, never redistributed).
    unavailable_factors: list[str] = field(default_factory=list)


# Weights excluding OI (15%), redistributed proportionally.
# Base sum without OI = 20+20+20+10+15 = 85
_BASE_WEIGHTS: dict[str, float] = {
    "VWAP": 20.0,
    "EMA": 20.0,
    "SUPERTREND": 20.0,
    "RSI": 10.0,
    "BREADTH": 15.0,
}
_TOTAL_BASE = sum(_BASE_WEIGHTS.values())
_W: dict[str, float] = {k: v / _TOTAL_BASE * 100.0 for k, v in _BASE_WEIGHTS.items()}

_BULLISH_REGIMES = frozenset({
    MarketRegime.TRENDING_BULLISH,
    MarketRegime.BREAKOUT_FORMING,
    MarketRegime.BREAKOUT,
})
_BEARISH_REGIMES = frozenset({
    MarketRegime.TRENDING_BEARISH,
    MarketRegime.BREAKDOWN_FORMING,
    MarketRegime.BREAKDOWN,
})
_NO_TRADE_REGIMES = frozenset({
    MarketRegime.RANGE_BOUND,
    MarketRegime.LOW_VOLATILITY,
    MarketRegime.UNCERTAIN,
})


def _data_confidence(provider_agreement: bool, regime_confidence: str) -> str:
    if provider_agreement and regime_confidence == "STRONG":
        return "HIGH"
    if provider_agreement and regime_confidence == "MODERATE":
        return "PARTIAL"
    return "LOW"


def _strength(winning_score: float, margin: float) -> str:
    if winning_score > 70 and margin > 25:
        return "STRONG"
    if winning_score > 55 and margin > 15:
        return "MODERATE"
    return "WEAK"


def vwap_unavailable_note() -> str:
    """T-364 (D-002, audit A-001/C-002/H-005): the NIFTY 50 index has no traded volume, so VWAP is UNAVAILABLE. Its
    weight is NOT redistributed to the other factors: the CE/PE scores keep their documented scale and the attainable
    maximum is lower. Thresholds (55 / 15 margin) are unchanged; this is disclosed, not tuned."""
    weight = _W["VWAP"]
    return (f"VWAP: UNAVAILABLE (index has no traded volume); its weight {weight:.1f} of 100 is not scored and not "
            f"redistributed, so the attainable directional score is {100 - weight:.1f}")


def determine_direction(regime_evidence: RegimeEvidence, close: float, vwap: float | None, *args,
                        **kwargs) -> DirectionEvidence:
    evidence = _determine_direction(regime_evidence, close, vwap, *args, **kwargs)
    if vwap is None or vwap <= 0:
        return replace(evidence, unavailable_factors=[vwap_unavailable_note()])
    return evidence


def _determine_direction(
    regime_evidence: RegimeEvidence,
    close: float,
    vwap: float | None,
    ema_20: float | None,
    supertrend_direction: int | None,
    rsi: float | None,
    breadth_signal: str,
    provider_agreement: bool,
    instrument: str = "NIFTY",
    timestamp: datetime | None = None,
    higher_timeframe_regime: str | None = None,
) -> DirectionEvidence:
    ts = timestamp or datetime.now(tz=timezone.utc)
    regime = regime_evidence.regime
    confidence = regime_evidence.confidence

    ce_score = 0.0
    pe_score = 0.0
    contributing: list[str] = []
    opposing: list[str] = []

    # VWAP
    if vwap is not None and vwap > 0:
        if close > vwap * 1.001:
            ce_score += _W["VWAP"]
            contributing.append("Price above VWAP")
        elif close < vwap * 0.999:
            pe_score += _W["VWAP"]
            opposing.append("Price below VWAP")

    # EMA alignment
    ema_align = regime_evidence.ema_alignment
    if ema_align == "BULLISH":
        ce_score += _W["EMA"]
        contributing.append("EMA alignment bullish")
    elif ema_align == "BEARISH":
        pe_score += _W["EMA"]
        opposing.append("EMA alignment bearish")

    # Supertrend
    if supertrend_direction == 1:
        ce_score += _W["SUPERTREND"]
        contributing.append("Supertrend bullish")
    elif supertrend_direction == -1:
        pe_score += _W["SUPERTREND"]
        opposing.append("Supertrend bearish")

    # RSI — OVERBOUGHT/OVERSOLD contribute 0 (do not chase)
    rsi_zone = regime_evidence.rsi_zone
    if rsi_zone == "BULLISH":
        ce_score += _W["RSI"]
        contributing.append("RSI in bullish zone")
    elif rsi_zone == "BEARISH":
        pe_score += _W["RSI"]
        opposing.append("RSI in bearish zone")

    # Breadth
    if breadth_signal == "BULLISH":
        ce_score += _W["BREADTH"]
        contributing.append("Market breadth bullish")
    elif breadth_signal == "BEARISH":
        pe_score += _W["BREADTH"]
        opposing.append("Market breadth bearish")

    # Higher-timeframe confluence (15m regime) — ±5 point overlay
    if higher_timeframe_regime:
        htf = higher_timeframe_regime.upper()
        if "BULL" in htf or "BREAKOUT" in htf:
            ce_score += 5.0
            contributing.append(f"15m regime {higher_timeframe_regime} confirms bullish")
        elif "BEAR" in htf or "BREAKDOWN" in htf:
            pe_score += 5.0
            contributing.append(f"15m regime {higher_timeframe_regime} confirms bearish")
        elif "RANGE" in htf or "UNCERTAIN" in htf:
            ce_score = max(0, ce_score - 5.0)
            pe_score = max(0, pe_score - 5.0)
            opposing.append(f"15m regime {higher_timeframe_regime} dampens conviction")

    # Surface regime conflicts into opposing factors
    for conflict in regime_evidence.conflicts:
        if conflict not in opposing:
            opposing.append(conflict)

    # Provider agreement cap
    if not provider_agreement:
        ce_score = min(ce_score, 60.0)
        pe_score = min(pe_score, 60.0)

    dc = _data_confidence(provider_agreement, confidence)

    # Hard NO_TRADE — regime type
    if regime in _NO_TRADE_REGIMES:
        return DirectionEvidence(
            timestamp=ts,
            instrument=instrument,
            bias=DirectionBias.NO_TRADE,
            strength="WEAK",
            data_confidence=dc,
            contributing_factors=contributing,
            opposing_factors=opposing,
            regime=regime,
            reasons=[f"Regime {regime} does not support directional trading"],
            block_reasons=[f"Regime is {regime}"],
        )

    # Hard NO_TRADE — confidence
    if confidence == "WEAK":
        return DirectionEvidence(
            timestamp=ts,
            instrument=instrument,
            bias=DirectionBias.NO_TRADE,
            strength="WEAK",
            data_confidence=dc,
            contributing_factors=contributing,
            opposing_factors=opposing,
            regime=regime,
            reasons=["Regime confidence too low for a directional trade"],
            block_reasons=["Regime confidence is WEAK"],
        )

    # Hard NO_TRADE — insufficient evidence
    if ce_score < 40 and pe_score < 40:
        return DirectionEvidence(
            timestamp=ts,
            instrument=instrument,
            bias=DirectionBias.NO_TRADE,
            strength="WEAK",
            data_confidence=dc,
            contributing_factors=contributing,
            opposing_factors=opposing,
            regime=regime,
            reasons=["Insufficient directional evidence from indicators"],
            block_reasons=[
                f"CE score {ce_score:.0f} and PE score {pe_score:.0f} both below 40"
            ],
        )

    # Conflict detection
    supertrend_signal = regime_evidence.supertrend_signal
    st_contradicts_ema = (
        (supertrend_signal == "BULLISH" and ema_align == "BEARISH")
        or (supertrend_signal == "BEARISH" and ema_align == "BULLISH")
    )

    block_reasons: list[str] = []
    if ce_score > 50 and pe_score > 50:
        block_reasons.append(
            f"Both CE ({ce_score:.0f}) and PE ({pe_score:.0f}) scores above 50"
        )
    if st_contradicts_ema:
        block_reasons.append(
            f"Supertrend ({supertrend_signal}) contradicts EMA alignment ({ema_align})"
        )

    if block_reasons:
        return DirectionEvidence(
            timestamp=ts,
            instrument=instrument,
            bias=DirectionBias.CONFLICT,
            strength="WEAK",
            data_confidence=dc,
            contributing_factors=contributing,
            opposing_factors=opposing,
            regime=regime,
            reasons=["Conflicting indicator signals prevent a directional call"],
            block_reasons=block_reasons,
        )

    ce_margin = ce_score - pe_score
    pe_margin = pe_score - ce_score

    # CE bias
    if ce_score > 55 and ce_margin > 15 and regime in _BULLISH_REGIMES:
        if rsi_zone == "OVERBOUGHT":
            return DirectionEvidence(
                timestamp=ts,
                instrument=instrument,
                bias=DirectionBias.NO_TRADE,
                strength="WEAK",
                data_confidence=dc,
                contributing_factors=contributing,
                opposing_factors=opposing,
                regime=regime,
                reasons=["RSI overbought — do not chase CE entry"],
                block_reasons=["RSI overbought blocks CE_BIAS"],
            )
        return DirectionEvidence(
            timestamp=ts,
            instrument=instrument,
            bias=DirectionBias.CE_BIAS,
            strength=_strength(ce_score, ce_margin),
            data_confidence=dc,
            contributing_factors=contributing,
            opposing_factors=opposing,
            regime=regime,
            reasons=[
                f"CE bias: score {ce_score:.0f}, margin over PE {ce_margin:.0f}",
                f"Regime {regime} supports bullish directional trade",
            ],
            block_reasons=[],
        )

    # PE bias
    if pe_score > 55 and pe_margin > 15 and regime in _BEARISH_REGIMES:
        if rsi_zone == "OVERSOLD":
            return DirectionEvidence(
                timestamp=ts,
                instrument=instrument,
                bias=DirectionBias.NO_TRADE,
                strength="WEAK",
                data_confidence=dc,
                contributing_factors=contributing,
                opposing_factors=opposing,
                regime=regime,
                reasons=["RSI oversold — do not chase PE entry"],
                block_reasons=["RSI oversold blocks PE_BIAS"],
            )
        return DirectionEvidence(
            timestamp=ts,
            instrument=instrument,
            bias=DirectionBias.PE_BIAS,
            strength=_strength(pe_score, pe_margin),
            data_confidence=dc,
            contributing_factors=contributing,
            opposing_factors=opposing,
            regime=regime,
            reasons=[
                f"PE bias: score {pe_score:.0f}, margin over CE {pe_margin:.0f}",
                f"Regime {regime} supports bearish directional trade",
            ],
            block_reasons=[],
        )

    return DirectionEvidence(
        timestamp=ts,
        instrument=instrument,
        bias=DirectionBias.NEUTRAL,
        strength="WEAK",
        data_confidence=dc,
        contributing_factors=contributing,
        opposing_factors=opposing,
        regime=regime,
        reasons=["No clear directional edge from combined indicators"],
        block_reasons=[],
    )
