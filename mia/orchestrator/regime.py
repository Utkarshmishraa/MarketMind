from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from orchestrator.contracts import MarketRegime

# T-875 (industry-standard audit 16 Oct 2026). RSI 70 / 30 are Wilder's overbought / oversold levels (J. Welles Wilder,
# "New Concepts in Technical Trading Systems", 1978). The 55 / 45 momentum bands and the ATR% volatility buckets below
# have no primary source: they are UNCALIBRATED constants, shown as such, and change only through a recorded study.
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30
RSI_BULL_BAND = 55          # UNCALIBRATED
RSI_BEAR_BAND = 45          # UNCALIBRATED
ATR_PCT_LOW = 0.3           # UNCALIBRATED: ATR14 as % of price, below = LOW volatility
ATR_PCT_NORMAL = 0.8        # UNCALIBRATED
ATR_PCT_HIGH = 1.5          # UNCALIBRATED: at or above = EXTREME
VWAP_BAND = 0.001           # UNCALIBRATED: price beyond VWAP by more than 0.1% counts as ABOVE / BELOW


@dataclass(frozen=True)
class RegimeEvidence:
    timestamp: datetime
    regime: MarketRegime
    confidence: str
    trend_score: int
    volatility_category: str
    ema_alignment: str
    supertrend_signal: str
    price_vs_vwap: str
    rsi_zone: str
    breadth_signal: str
    reasons: list[str]
    conflicts: list[str]


def classify_regime(
    close: float,
    ema_20: float | None,
    ema_50: float | None,
    ema_200: float | None,
    supertrend_direction: int | None,
    supertrend_crossover: bool | None,
    rsi: float | None,
    vwap: float | None,
    atr: float | None,
    atr_pct: float | None,
    breadth_signal: str = "INSUFFICIENT",
    prior_regime: MarketRegime | None = None,
    timestamp: datetime | None = None,
) -> RegimeEvidence:
    ts = timestamp or datetime.now(tz=timezone.utc)
    trend_score = 0
    reasons: list[str] = []
    conflicts: list[str] = []

    # EMA alignment
    if ema_20 is None or ema_50 is None or ema_200 is None:
        ema_alignment = "INSUFFICIENT"
        ema_delta = 0
    elif ema_20 > ema_50 and ema_50 > ema_200:
        ema_alignment = "BULLISH"
        ema_delta = 2
        reasons.append("EMA20 > EMA50 > EMA200 — strongly bullish alignment")
    elif ema_20 > ema_50 and close > ema_200:
        ema_alignment = "BULLISH"
        ema_delta = 1
        reasons.append("EMA20 > EMA50 and price above EMA200")
    elif ema_20 < ema_50 and ema_50 < ema_200:
        ema_alignment = "BEARISH"
        ema_delta = -2
        reasons.append("EMA20 < EMA50 < EMA200 — strongly bearish alignment")
    elif ema_20 < ema_50 and close < ema_200:
        ema_alignment = "BEARISH"
        ema_delta = -1
        reasons.append("EMA20 < EMA50 and price below EMA200")
    else:
        ema_alignment = "MIXED"
        ema_delta = 0

    trend_score += ema_delta

    # Supertrend
    crossover_detected = supertrend_crossover is True

    if supertrend_direction is None:
        supertrend_signal = "UNAVAILABLE"
        st_delta = 0
    elif crossover_detected:
        supertrend_signal = "CROSSOVER"
        st_delta = 0
    elif supertrend_direction == 1:
        supertrend_signal = "BULLISH"
        st_delta = 1
        reasons.append("Supertrend direction bullish")
    elif supertrend_direction == -1:
        supertrend_signal = "BEARISH"
        st_delta = -1
        reasons.append("Supertrend direction bearish")
    else:
        supertrend_signal = "UNAVAILABLE"
        st_delta = 0

    trend_score += st_delta

    # Price vs VWAP
    if vwap is None or vwap <= 0:
        price_vs_vwap = "UNAVAILABLE"
        vwap_delta = 0
    elif close > vwap * (1 + VWAP_BAND):
        price_vs_vwap = "ABOVE"
        vwap_delta = 1
        reasons.append(f"Price above VWAP by >{VWAP_BAND:.1%} (UNCALIBRATED band)")
    elif close < vwap * (1 - VWAP_BAND):
        price_vs_vwap = "BELOW"
        vwap_delta = -1
        reasons.append(f"Price below VWAP by >{VWAP_BAND:.1%} (UNCALIBRATED band)")
    else:
        price_vs_vwap = "AT"
        vwap_delta = 0

    trend_score += vwap_delta

    # RSI zone
    if rsi is None:
        rsi_zone = "UNAVAILABLE"
        rsi_delta = 0
    elif rsi > RSI_OVERBOUGHT:
        rsi_zone = "OVERBOUGHT"
        rsi_delta = 0
    elif rsi >= RSI_BULL_BAND:
        rsi_zone = "BULLISH"
        rsi_delta = 1
        reasons.append(f"RSI {rsi:.1f} in bullish zone ({RSI_BULL_BAND}–{RSI_OVERBOUGHT}, UNCALIBRATED band)")
    elif rsi >= RSI_BEAR_BAND:
        rsi_zone = "NEUTRAL"
        rsi_delta = 0
    elif rsi >= RSI_OVERSOLD:
        rsi_zone = "BEARISH"
        rsi_delta = -1
        reasons.append(f"RSI {rsi:.1f} in bearish zone ({RSI_OVERSOLD}–{RSI_BEAR_BAND}, UNCALIBRATED band)")
    else:
        rsi_zone = "OVERSOLD"
        rsi_delta = 0

    trend_score += rsi_delta

    # Breadth contribution
    if breadth_signal == "BULLISH":
        breadth_delta = 1
        reasons.append("Market breadth bullish")
    elif breadth_signal == "BEARISH":
        breadth_delta = -1
        reasons.append("Market breadth bearish")
    else:
        breadth_delta = 0

    trend_score += breadth_delta

    # Volatility category
    if atr_pct is None:
        volatility_category = "NORMAL"
    elif atr_pct < ATR_PCT_LOW:
        volatility_category = "LOW"
    elif atr_pct < ATR_PCT_NORMAL:
        volatility_category = "NORMAL"
    elif atr_pct < ATR_PCT_HIGH:
        volatility_category = "HIGH"
    else:
        volatility_category = "EXTREME"

    # Conflict detection
    if supertrend_signal == "BULLISH" and rsi_zone == "OVERBOUGHT":
        conflicts.append("Supertrend bullish but RSI overbought")

    if ema_delta >= 2 and price_vs_vwap == "BELOW":
        conflicts.append("Strong EMA bullish but price below VWAP")

    if supertrend_signal == "BEARISH" and breadth_signal == "BULLISH":
        conflicts.append("Supertrend bearish but breadth bullish")
    elif supertrend_signal == "BULLISH" and breadth_signal == "BEARISH":
        conflicts.append("Supertrend bullish but breadth bearish")

    # Base regime from score
    if trend_score >= 3:
        regime: MarketRegime = MarketRegime.TRENDING_BULLISH
        confidence = "STRONG" if trend_score >= 4 else "MODERATE"
    elif trend_score == 2:
        regime = MarketRegime.BREAKOUT_FORMING
        confidence = "MODERATE"
    elif trend_score == -2:
        regime = MarketRegime.BREAKDOWN_FORMING
        confidence = "MODERATE"
    elif trend_score <= -3:
        regime = MarketRegime.TRENDING_BEARISH
        confidence = "STRONG" if trend_score <= -4 else "MODERATE"
    else:
        regime = MarketRegime.RANGE_BOUND
        confidence = "WEAK"

    # Overrides
    if crossover_detected:
        regime = MarketRegime.UNCERTAIN
        confidence = "WEAK"
    elif volatility_category == "EXTREME" and abs(trend_score) < 3:
        regime = MarketRegime.HIGH_VOLATILITY
        confidence = "WEAK"
    elif volatility_category == "LOW" and abs(trend_score) <= 1:
        regime = MarketRegime.LOW_VOLATILITY
        confidence = "WEAK"

    return RegimeEvidence(
        timestamp=ts,
        regime=regime,
        confidence=confidence,
        trend_score=trend_score,
        volatility_category=volatility_category,
        ema_alignment=ema_alignment,
        supertrend_signal=supertrend_signal,
        price_vs_vwap=price_vs_vwap,
        rsi_zone=rsi_zone,
        breadth_signal=breadth_signal,
        reasons=reasons,
        conflicts=conflicts,
    )
