from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ideas import clock as clk
from ideas.contracts import MarketRegime

# T-875 (industry-standard audit 16 Oct 2026). RSI 70 / 30 are Wilder's overbought / oversold levels (J. Welles Wilder,
# "New Concepts in Technical Trading Systems", 1978): a published definition, kept here.
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30
# T-1161: the mutable thresholds (RSI momentum bands, ATR% volatility buckets, VWAP band) are versioned config,
# core/config/regime_policy.yaml, read through policy(); values unchanged, all UNCALIBRATED.
POLICY_FILE = Path(__file__).resolve().parents[2] / "config" / "regime_policy.yaml"


class RegimePolicyError(ValueError):
    """regime_policy.yaml is missing a value, has a wrong unit or an impossible order: refused, never guessed."""


@dataclass(frozen=True)
class RegimePolicy:
    version: str            # v<version>-<sha256 of the file, 12>: what decided a classification (provenance)
    rsi_bull_band: float
    rsi_bear_band: float
    atr_pct_low: float
    atr_pct_normal: float
    atr_pct_high: float
    vwap_band: float


def _number(block: dict, key: str, where: str) -> float:
    value = block.get(key) if isinstance(block, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RegimePolicyError(f"{where}.{key} must be a number, got {value!r}")
    return value   # as written: 55 stays 55 in the reason text (parity with the old constants)


def parse_policy(raw: bytes) -> RegimePolicy:
    """The validated policy of one file content. Units and ranges: RSI bands inside Wilder's 30-70 with bear < bull;
    ATR% 0 < low < normal < high <= 20 (percent of price); VWAP band a fraction 0 < band < 0.05."""
    import yaml
    try:
        doc = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        raise RegimePolicyError(f"regime_policy.yaml is not valid YAML: {exc}") from None
    version = doc.get("version") if isinstance(doc, dict) else None
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise RegimePolicyError(f"version must be a whole number >= 1, got {version!r}")
    rsi, atr = doc.get("rsi_momentum"), doc.get("atr_pct")
    bull, bear = _number(rsi, "bull_band", "rsi_momentum"), _number(rsi, "bear_band", "rsi_momentum")
    if not RSI_OVERSOLD < bear < bull < RSI_OVERBOUGHT:
        raise RegimePolicyError(f"rsi_momentum needs {RSI_OVERSOLD} < bear_band < bull_band < {RSI_OVERBOUGHT}, "
                                f"got bear {bear}, bull {bull}")
    low, normal, high = (_number(atr, k, "atr_pct") for k in ("low", "normal", "high"))
    if not 0 < low < normal < high <= 20:
        raise RegimePolicyError(f"atr_pct needs 0 < low < normal < high <= 20 (% of price), got {low}, {normal}, {high}")
    band = _number(doc, "vwap_band", "regime_policy")
    if not 0 < band < 0.05:
        raise RegimePolicyError(f"vwap_band is a fraction of price, 0 < band < 0.05, got {band}")
    return RegimePolicy(f"v{version}-{hashlib.sha256(raw).hexdigest()[:12]}", bull, bear, low, normal, high, band)


_CACHE: dict[str, tuple[bytes, RegimePolicy]] = {}


def policy(path: Path | None = None) -> RegimePolicy:
    """regime_policy.yaml (MIA_REGIME_POLICY_FILE only for tests), parsed once per content; an edit applies on the next
    call. Missing or invalid: RegimePolicyError (fail closed: no regime is classified on a guessed threshold)."""
    source = Path(path or os.getenv("MIA_REGIME_POLICY_FILE") or POLICY_FILE)
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise RegimePolicyError(f"regime_policy.yaml unreadable: {type(exc).__name__}") from None
    hit = _CACHE.get(str(source))
    if hit is None or hit[0] != raw:
        hit = (raw, parse_policy(raw))
        _CACHE[str(source)] = hit
    return hit[1]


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
    policy_version: str | None = None   # T-1161: the regime_policy.yaml version that decided it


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
    ts = timestamp or clk.now()   # T-3377: the engine path (the lane regime window) reads time through the clock seam
    pol = policy()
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
    elif close > vwap * (1 + pol.vwap_band):
        price_vs_vwap = "ABOVE"
        vwap_delta = 1
        reasons.append(f"Price above VWAP by >{pol.vwap_band:.1%} (UNCALIBRATED band)")
    elif close < vwap * (1 - pol.vwap_band):
        price_vs_vwap = "BELOW"
        vwap_delta = -1
        reasons.append(f"Price below VWAP by >{pol.vwap_band:.1%} (UNCALIBRATED band)")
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
    elif rsi >= pol.rsi_bull_band:
        rsi_zone = "BULLISH"
        rsi_delta = 1
        reasons.append(f"RSI {rsi:.1f} in bullish zone ({pol.rsi_bull_band}–{RSI_OVERBOUGHT}, UNCALIBRATED band)")
    elif rsi >= pol.rsi_bear_band:
        rsi_zone = "NEUTRAL"
        rsi_delta = 0
    elif rsi >= RSI_OVERSOLD:
        rsi_zone = "BEARISH"
        rsi_delta = -1
        reasons.append(f"RSI {rsi:.1f} in bearish zone ({RSI_OVERSOLD}–{pol.rsi_bear_band}, UNCALIBRATED band)")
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
    elif atr_pct < pol.atr_pct_low:
        volatility_category = "LOW"
    elif atr_pct < pol.atr_pct_normal:
        volatility_category = "NORMAL"
    elif atr_pct < pol.atr_pct_high:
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
        policy_version=pol.version,
    )
