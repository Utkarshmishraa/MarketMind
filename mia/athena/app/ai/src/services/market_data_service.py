"""
Fetches OHLCV data from the shared candle provider layer and computes
deterministic technical indicators.

Results are cached in-memory for 5 minutes (configurable via MARKET_DATA_CACHE_TTL_SECONDS)
so that parallel scan workers don't re-fetch within the same cycle.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from src.core.numbers import finite_or

_import_error: str | None = None
_pd_import_error: str | None = None
_yf_import_error: str | None = None
_pd_available = False
_yf_available = False

try:
    import numpy as _np  # noqa: F401 — imported for pandas/yf compatibility
    import pandas as pd
    _pd_available = True
except ImportError as _e:
    _pd_import_error = str(_e)

import logging as _logging

from src.services.signal_calibration_service import get_runtime_params, DEFAULT_RUNTIME_PARAMS
from src.services.technical_decision_service import build_technical_decision_envelope

log = _logging.getLogger(__name__)

try:
    import yfinance as yf
    _logging.getLogger("yfinance").setLevel(_logging.CRITICAL)
    _logging.getLogger("yfinance.utils").setLevel(_logging.CRITICAL)
    _yf_available = True
except ImportError as _e:
    _yf_import_error = str(_e)

_import_error = _pd_import_error or _yf_import_error

_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL = int(__import__("os").environ.get("MARKET_DATA_CACHE_TTL_SECONDS", "300"))
_YF_TIMEOUT = int(__import__("os").environ.get("MARKET_DATA_YF_TIMEOUT_SECONDS", "6"))

# Global rate-limit circuit breaker: when any worker receives a 429, all workers
# pause until this timestamp clears.  Prevents thundering-herd re-hit.
_YF_RL_UNTIL: float = 0.0
_YF_RL_LOCK = threading.Lock()
_YF_RL_PAUSE_SECONDS = int(__import__("os").environ.get("MARKET_DATA_YF_RL_PAUSE_SECONDS", "90"))


# ─── Cache helpers ────────────────────────────────────────────────────────────

def _cache_get(symbol: str) -> dict | None:
    with _CACHE_LOCK:
        entry = _CACHE.get(symbol)
    if not entry:
        return None
    fetched_at, result = entry
    if time.time() - fetched_at > _CACHE_TTL:
        return None
    return result


def _cache_set(symbol: str, result: dict) -> None:
    with _CACHE_LOCK:
        _CACHE[symbol] = (time.time(), result)


# ─── Technical indicator helpers ─────────────────────────────────────────────

def _safe(series: "pd.Series", decimals: int = 2) -> float:
    try:
        v = float(series.iloc[-1])
        return round(v, decimals) if v == v else 0.0  # nan guard
    except Exception:
        return 0.0


def _rsi(close: "pd.Series", period: int = 14) -> "float | None":
    """Wilder RSI (C-003). None when undefined (too few bars or a flat window), never 50."""
    from src.services import wilder_indicators as _wi
    val = float(_wi.rsi(close, period).iloc[-1])
    return round(val, 2) if val == val else None


def _macd(close: "pd.Series") -> tuple[float, float, float]:
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    line = ema12 - ema26
    signal = line.ewm(span=9, adjust=False).mean()
    hist = line - signal
    return _safe(line, 4), _safe(signal, 4), _safe(hist, 4)


def _bollinger(close: "pd.Series", period: int = 20) -> tuple[float, float, float]:
    sma = close.rolling(period).mean()
    std = close.rolling(period).std(ddof=0)  # Bollinger's definition: population standard deviation
    return _safe(sma + 2 * std), _safe(sma), _safe(sma - 2 * std)


def _atr(high: "pd.Series", low: "pd.Series", close: "pd.Series", period: int = 14) -> float:
    from src.services import wilder_indicators as _wi
    return _safe(_wi.atr(high, low, close, period))  # Wilder ATR (C-003)


def _weekly_trend_confirmation(close: "pd.Series") -> tuple[bool, dict]:
    weekly = close.resample("W-FRI").last().dropna()
    if len(weekly) < 8:
        return False, {
            "confirmed": False,
            "trend": "UNKNOWN",
            "weeklyClose": round(float(weekly.iloc[-1]), 2) if len(weekly) else 0.0,
            "ema8": 0.0,
            "ema21": 0.0,
        }
    ema8 = weekly.ewm(span=8, adjust=False).mean()
    ema21 = weekly.ewm(span=21, adjust=False).mean()
    weekly_close = round(float(weekly.iloc[-1]), 2)
    ema8_value = round(float(ema8.iloc[-1]), 2)
    ema21_value = round(float(ema21.iloc[-1]), 2)
    confirmed = weekly_close > ema8_value > ema21_value
    trend = "BULLISH" if confirmed else ("BEARISH" if weekly_close < ema8_value < ema21_value else "SIDEWAYS")
    return confirmed, {
        "confirmed": confirmed,
        "trend": trend,
        "weeklyClose": weekly_close,
        "ema8": ema8_value,
        "ema21": ema21_value,
    }


def _resolve_active_levels(
    price: float,
    level_slice_high: "pd.Series",
    level_slice_low: "pd.Series",
) -> tuple[float, float]:
    """Return active support below price and active resistance above price.

    If the prior structural resistance has already been broken, it is treated as
    support and the next overhead high becomes active resistance.
    """
    highs = sorted({round(float(value), 2) for value in level_slice_high.dropna().tolist() if float(value) > 0})
    lows = sorted({round(float(value), 2) for value in level_slice_low.dropna().tolist() if float(value) > 0})

    support_candidates = [value for value in lows if value <= price]
    resistance_candidates = [value for value in highs if value > price]

    support = round(max(support_candidates), 2) if support_candidates else (round(min(lows), 2) if lows else 0.0)
    resistance = round(min(resistance_candidates), 2) if resistance_candidates else 0.0

    broken_resistances = [value for value in highs if value <= price]
    if broken_resistances:
        support = max(support, round(max(broken_resistances), 2))

    return support, resistance


def _build_breakout_context(
    close: "pd.Series",
    high_s: "pd.Series",
    price: float,
    pct_change: float,
    vol_ratio: float,
    day_high: float,
    sma20: float,
    sma50: float,
    runtime_params: dict[str, float],
    vol: "pd.Series | None" = None,
) -> dict:
    lookback = min(60, max(1, len(high_s) - 1))
    if lookback > 0 and len(high_s) > 1:
        prior_highs = high_s.iloc[-(lookback + 1):-1]
    else:
        prior_highs = high_s.iloc[-1:]
    reference_resistance = round(float(prior_highs.max()), 2) if len(prior_highs) else day_high
    close_buffer_pct = float(runtime_params["breakout_close_buffer_pct"])
    near_high_pct = float(runtime_params["breakout_close_near_high_pct"])
    volume_floor = float(runtime_params["breakout_confirmation_volume_ratio"])
    close_confirmed = bool(
        reference_resistance > 0 and price >= reference_resistance * (1.0 + close_buffer_pct / 100.0)
    )
    intraday_broke_resistance = bool(
        reference_resistance > 0 and day_high >= reference_resistance * (1.0 + close_buffer_pct / 100.0)
    )
    close_near_high = bool(price > 0 and ((day_high - price) / price * 100.0) <= near_high_pct)
    positive_close = pct_change > 0
    volume_confirmed = vol_ratio >= volume_floor
    daily_trend_confirmed = sma50 is not None and price > sma20 > sma50
    weekly_confirmed, weekly_context = _weekly_trend_confirmation(close)
    multi_timeframe_confirmed = daily_trend_confirmed and weekly_confirmed
    quality_checks = [
        close_confirmed,
        volume_confirmed,
        multi_timeframe_confirmed,
        close_near_high,
        positive_close,
    ]
    quality_score = round(sum(1 for passed in quality_checks if passed) / len(quality_checks), 2)

    # ── Pre-breakout detection ─────────────────────────────────────────
    # Fires BEFORE a breakout is confirmed — price approaching resistance
    # with building volume gives early warning so users can act first.
    approaching_gap_pct = 0.0
    approaching_breakout = False
    if reference_resistance > price > 0:
        approaching_gap_pct = round((reference_resistance - price) / price * 100.0, 2)
        approaching_breakout = bool(
            0.0 < approaching_gap_pct <= 3.0  # within 3 % of resistance
            and vol_ratio >= 1.2               # volume building (accumulation)
            and price > sma20                  # above short-term trend
        )

    # Volume acceleration: 3-day rolling avg vs prior 3-day avg (+20 % = acceleration)
    volume_acceleration = False
    if vol is not None and len(vol) >= 7:
        try:
            recent_avg = float(vol.iloc[-3:].mean())
            prior_avg = float(vol.iloc[-7:-3].mean())
            volume_acceleration = bool(prior_avg > 0 and recent_avg / prior_avg >= 1.2)
        except Exception:
            volume_acceleration = False

    return {
        "referenceResistance": reference_resistance,
        "closeConfirmed": close_confirmed,
        "intradayBrokeResistance": intraday_broke_resistance,
        "failedIntradayBreakout": intraday_broke_resistance and not close_confirmed,
        "closeNearHigh": close_near_high,
        "positiveClose": positive_close,
        "volumeConfirmed": volume_confirmed,
        "dailyTrendConfirmed": daily_trend_confirmed,
        "multiTimeframeConfirmed": multi_timeframe_confirmed,
        "qualityScore": quality_score,
        "weekly": weekly_context,
        "approachingBreakout": approaching_breakout,
        "approachingResistanceGapPct": approaching_gap_pct,
        "volumeAcceleration": volume_acceleration,
    }


def _finalize_breakout_signal(signal: str, confidence: float, breakout_context: dict, runtime_params: dict[str, float]) -> tuple[str, float]:
    if signal != "BREAKOUT":
        return signal, confidence
    confidence_floor = float(runtime_params["breakout_quality_confidence_floor"])
    # Hard reject: intraday touch without close confirmation or negative-close day
    if breakout_context.get("failedIntradayBreakout") or not breakout_context.get("positiveClose", True):
        return "WATCH", min(confidence, 0.6)
    # Hard require: closing price must be above resistance — without this it is not a breakout
    if not breakout_context.get("closeConfirmed", False):
        return "BUY WATCH", min(confidence, 0.72)
    # Close confirmed + positive close = legitimate breakout.  Quality checks calibrate
    # confidence rather than demoting the signal — a confirmed resistance break IS a BREAKOUT.
    vol_confirmed = breakout_context.get("volumeConfirmed", False)
    multi_confirmed = breakout_context.get("multiTimeframeConfirmed", False)
    if not vol_confirmed and not multi_confirmed:
        # Minimum-quality breakout: price closed above resistance but neither volume nor
        # weekly trend confirmed.  Keep label, cap confidence at floor.
        return signal, min(confidence, max(confidence_floor, 0.76))
    if not vol_confirmed or not multi_confirmed:
        # One key confirmation missing — still a BREAKOUT, moderate confidence
        return signal, min(confidence, max(confidence_floor, 0.80))
    # Both volume and multi-timeframe confirmed — high-quality breakout
    adjusted = max(confidence, confidence_floor)
    if not breakout_context.get("closeNearHigh", False):
        adjusted = min(adjusted, 0.84)
    return signal, adjusted


def _entry_risk_reward_metrics(price: float, support: float, resistance: float) -> dict[str, float | None]:
    if price <= 0:
        return {"riskPerShare": None, "rewardPerShare": None, "riskReward": None, "resistanceGapPct": None}

    risk_per_share = round(price - support, 2) if 0 < support < price else None
    if resistance > 0:
        reward_per_share = round(max(0.0, resistance - price), 2)
        resistance_gap_pct = round((max(0.0, resistance - price) / price) * 100.0, 2)
    else:
        reward_per_share = None
        resistance_gap_pct = None

    risk_reward = None
    if risk_per_share is not None and risk_per_share > 0 and reward_per_share is not None:
        risk_reward = round(reward_per_share / risk_per_share, 2)

    return {
        "riskPerShare": risk_per_share,
        "rewardPerShare": reward_per_share,
        "riskReward": risk_reward,
        "resistanceGapPct": resistance_gap_pct,
    }


def _is_exceptional_breakout_candidate(
    signal: str,
    breakout_context: dict,
    vol_ratio: float,
    runtime_params: dict[str, float],
) -> bool:
    if str(signal or "").upper() != "BREAKOUT":
        return False
    return (
        bool((breakout_context or {}).get("closeConfirmed"))
        and bool((breakout_context or {}).get("multiTimeframeConfirmed"))
        and float((breakout_context or {}).get("qualityScore") or 0.0)
        >= float(runtime_params["entry_exceptional_breakout_quality_floor"])
        and vol_ratio >= float(runtime_params["entry_exceptional_volume_ratio"])
    )


def _finalize_entry_signal(
    signal: str,
    confidence: float,
    *,
    pct_change: float,
    trend: str,
    macd_hist: float,
    fresh_crossovers: list[dict],
    runtime_params: dict[str, float],
    price: float = 0.0,
    rsi: float | None = None,
    vol_ratio: float = 0.0,
    support: float = 0.0,
    resistance: float = 0.0,
    breakout_context: dict | None = None,
) -> tuple[str, float, dict]:
    upper = str(signal or "").upper()
    risk_metrics = _entry_risk_reward_metrics(float(price or 0.0), float(support or 0.0), float(resistance or 0.0))
    exceptional_breakout = _is_exceptional_breakout_candidate(
        upper,
        breakout_context or {},
        float(vol_ratio or 0.0),
        runtime_params,
    )
    context = {
        "eligible": upper in {"BUY", "BREAKOUT"},
        "status": "confirmed" if upper in {"BUY", "BREAKOUT"} else "not_applicable",
        "reasons": [],
        "adverseDayWatchPct": float(runtime_params["entry_adverse_day_watch_pct"]),
        "adverseDayBlockPct": float(runtime_params["entry_adverse_day_block_pct"]),
        "riskReward": risk_metrics["riskReward"],
        "resistanceGapPct": risk_metrics["resistanceGapPct"],
        "isExceptionalBreakout": exceptional_breakout,
    }
    if upper not in {"BUY", "BREAKOUT"}:
        return signal, confidence, context

    sell_crossovers = [
        crossover
        for crossover in fresh_crossovers
        if str(crossover.get("signal") or "").upper() == "SELL"
    ]
    block_pct = float(runtime_params["entry_adverse_day_block_pct"])
    watch_pct = float(runtime_params["entry_adverse_day_watch_pct"])
    blocking_reasons: list[str] = []
    waiting_reasons: list[str] = []
    rr_watch_floor = float(runtime_params["entry_risk_reward_watch_floor"])
    rr_block_floor = float(runtime_params["entry_risk_reward_block_floor"])
    resistance_watch_pct = float(runtime_params["entry_resistance_gap_watch_pct"])
    resistance_block_pct = float(runtime_params["entry_resistance_gap_block_pct"])
    chase_watch_pct = float(runtime_params["entry_day_chase_watch_pct"])
    chase_block_pct = float(runtime_params["entry_day_chase_block_pct"])
    rsi_watch_threshold = float(runtime_params["entry_rsi_watch_threshold"])
    rsi_block_threshold = float(runtime_params["entry_rsi_block_threshold"])

    if pct_change <= block_pct:
        blocking_reasons.append("adverse_day_move")
    if len(sell_crossovers) >= 2:
        blocking_reasons.append("multiple_fresh_sell_crossovers")

    risk_reward = risk_metrics["riskReward"]
    if risk_reward is not None and risk_reward < rr_block_floor:
        blocking_reasons.append("poor_risk_reward")
    elif risk_reward is not None and risk_reward < rr_watch_floor:
        waiting_reasons.append("suboptimal_risk_reward")

    resistance_gap_pct = risk_metrics["resistanceGapPct"]
    if resistance_gap_pct is not None and resistance_gap_pct < resistance_block_pct:
        blocking_reasons.append("resistance_too_close")
    elif resistance_gap_pct is not None and resistance_gap_pct < resistance_watch_pct:
        waiting_reasons.append("limited_upside_to_resistance")

    if not exceptional_breakout:
        if pct_change >= chase_block_pct:
            blocking_reasons.append("late_chase_move")
        elif pct_change >= chase_watch_pct:
            waiting_reasons.append("extended_intraday_move")
        if rsi is not None and rsi >= rsi_block_threshold:
            blocking_reasons.append("rsi_overextended")
        elif rsi is not None and rsi >= rsi_watch_threshold:
            waiting_reasons.append("rsi_near_overextended")

    if blocking_reasons:
        context.update({"status": "blocked", "reasons": blocking_reasons + waiting_reasons})
        return "WATCH", min(confidence, 0.60), context

    if pct_change <= watch_pct:
        waiting_reasons.append("adverse_day_move")
    if sell_crossovers:
        waiting_reasons.append("fresh_sell_crossover")
    if str(trend or "").upper() != "BULLISH" and macd_hist < 0:
        waiting_reasons.append("momentum_not_confirmed")
    if waiting_reasons:
        context.update({"status": "waiting_confirmation", "reasons": waiting_reasons})
        return "BUY WATCH", min(confidence, 0.72), context

    return signal, confidence, context


def _apply_entry_confidence_penalty(
    signal: str,
    confidence: float,
    *,
    price: float,
    support: float,
    high52: float,
    rsi: float,
    pct_change: float,
    vol_ratio: float,
    breakout_context: dict,
    runtime_params: dict[str, float],
) -> tuple[float, list[str], float]:
    upper = str(signal or "").upper()
    if upper not in {"BUY", "BREAKOUT"}:
        return round(confidence, 4), [], 0.0

    exceptional_breakout = _is_exceptional_breakout_candidate(
        upper,
        breakout_context or {},
        float(vol_ratio or 0.0),
        runtime_params,
    )
    relief = float(runtime_params["confidence_penalty_exceptional_relief_factor"]) if exceptional_breakout else 1.0

    reasons: list[str] = []
    penalty = 0.0

    rsi_watch = float(runtime_params["confidence_penalty_rsi_watch_threshold"])
    rsi_block = float(runtime_params["confidence_penalty_rsi_block_threshold"])
    if rsi is not None and rsi >= rsi_block:
        penalty += float(runtime_params["confidence_penalty_rsi_block"]) * relief
        reasons.append("rsi_overextended")
    elif rsi is not None and rsi >= rsi_watch:
        penalty += float(runtime_params["confidence_penalty_rsi_watch"]) * relief
        reasons.append("rsi_near_overextended")

    day_move_watch = float(runtime_params["confidence_penalty_day_move_watch_pct"])
    day_move_block = float(runtime_params["confidence_penalty_day_move_block_pct"])
    if pct_change >= day_move_block:
        penalty += float(runtime_params["confidence_penalty_day_move_block"]) * relief
        reasons.append("late_chase_move")
    elif pct_change >= day_move_watch:
        penalty += float(runtime_params["confidence_penalty_day_move_watch"]) * relief
        reasons.append("extended_intraday_move")

    if support > 0 and price > support:
        support_distance_pct = ((price - support) / support) * 100.0
        support_dist_watch = float(runtime_params["confidence_penalty_support_distance_watch_pct"])
        support_dist_block = float(runtime_params["confidence_penalty_support_distance_block_pct"])
        if support_distance_pct >= support_dist_block:
            penalty += float(runtime_params["confidence_penalty_support_distance_block"]) * relief
            reasons.append("far_from_support")
        elif support_distance_pct >= support_dist_watch:
            penalty += float(runtime_params["confidence_penalty_support_distance_watch"]) * relief
            reasons.append("elevated_distance_from_support")

    if high52 > 0:
        high_distance_pct = ((high52 - price) / high52) * 100.0
        near_52w_threshold = float(runtime_params["confidence_penalty_near_52w_high_pct"])
        if high_distance_pct >= 0 and high_distance_pct <= near_52w_threshold:
            penalty += float(runtime_params["confidence_penalty_near_52w_high"]) * relief
            reasons.append("near_52w_high")

    adjusted = max(0.30, min(0.95, confidence - penalty))
    return round(adjusted, 4), reasons, round(penalty, 4)


# ─── Signal derivation ────────────────────────────────────────────────────────

def _actionable_confidence(
    score: float,
    entry_threshold: float,
    escalation_threshold: float,
    components: list | None = None,
) -> float:
    """
    Compute signal confidence from composite score + per-component quality.

    Base range is [0.60, 0.82] for a BUY (progress 0→1) and continues toward
    0.95 for BREAKOUT (progress > 1).  Per-component quality bonuses then shift
    individual signals up or down by up to ±0.12, producing a realistic spread
    instead of a narrow cluster around a single value.

    Key design intent (per MDP rule 3):
      - Every number is deterministic — no AI involvement here.
      - Confidence must reflect BOTH how far above the threshold the score is
        AND how many independent indicators agree on the direction.
    """
    strength = abs(score)
    entry = abs(entry_threshold)
    escalation = max(entry + 0.01, abs(escalation_threshold))
    progress = max(0.0, (strength - entry) / (escalation - entry))
    base = min(0.95, 0.60 + progress * 0.22)

    if not components:
        return base

    direction = 1.0 if score > 0 else -1.0
    cmap = {c.get("factor", ""): finite_or(c.get("rawScore"), 0) for c in components}

    bonus = 0.0

    # Volume confirmation — the highest-quality single signal boost
    vol = cmap.get("Volume confirmation", 0) * direction
    if vol >= 0.50:    bonus += 0.06   # breakout-grade volume
    elif vol >= 0.30:  bonus += 0.03   # above-average confirmation
    elif vol > 0:      bonus += 0.01
    elif vol <= -0.20: bonus -= 0.04   # low-volume signal = structural weakness

    # Trend alignment (SMA20 > SMA50 > SMA200 or inverse)
    talign = cmap.get("Trend alignment", 0) * direction
    if talign > 0:    bonus += 0.04    # full trend stack confirms direction
    elif talign < 0:  bonus -= 0.03    # counter-trend setup = lower conviction

    # SMA200 long-term bias
    sma200 = cmap.get("SMA 200 trend", 0) * direction
    if sma200 > 0:    bonus += 0.02
    elif sma200 < 0:  bonus -= 0.02

    # MACD momentum histogram
    macd = cmap.get("MACD momentum", 0) * direction
    if macd > 0:      bonus += 0.02

    # Bollinger: oversold/overbought extension
    boll = cmap.get("Bollinger position", 0) * direction
    if boll > 0:      bonus += 0.01

    # Breadth: fraction of all indicators that agree with the signal direction
    all_scores = [v for v in cmap.values() if v != 0]
    if all_scores:
        confirming = sum(1 for v in all_scores if v * direction > 0.05)
        breadth = confirming / len(all_scores)
        # Centered adjustment: full agreement → +0.04, minority → -0.02
        bonus += breadth * 0.06 - 0.02

    return max(0.30, min(0.95, base + bonus))


def _technical_score_components(
    price: float, rsi: float, macd_hist: float,
    sma20: float, sma50: float, sma200: float,
    bb_upper: float, bb_lower: float,
    support: float, resistance: float,
    vol_ratio: float, pct_change: float,
    runtime_params: dict,
) -> list[dict]:
    components: list[dict] = []

    if rsi is None:
        rsi_score = None  # undefined RSI contributes nothing (never a fake neutral 50)
    elif rsi < 30:
        rsi_score = float(runtime_params["rsi_oversold_strong_weight"])
    elif rsi < 40:
        rsi_score = float(runtime_params["rsi_oversold_weight"])
    elif rsi > 70:
        rsi_score = -float(runtime_params["rsi_overbought_strong_weight"])
    elif rsi > 60:
        rsi_score = -float(runtime_params["rsi_overbought_weight"])
    else:
        rsi_score = float(runtime_params["rsi_neutral_weight"])
    if rsi_score is not None:
        components.append({"factor": "RSI", "rawScore": rsi_score})

    components.extend([
        {
            "factor": "MACD momentum",
            "rawScore": (
                float(runtime_params["macd_positive_weight"])
                if macd_hist > 0
                else -float(runtime_params["macd_positive_weight"])
            ),
        },
        *([{
            "factor": "SMA 200 trend",
            "rawScore": (
                float(runtime_params["sma200_trend_weight"])
                if price > sma200
                else -float(runtime_params["sma200_trend_weight"])
            ),
        }] if sma200 is not None else []),
        *([{
            "factor": "SMA 50 trend",
            "rawScore": (
                float(runtime_params["sma50_trend_weight"])
                if price > sma50
                else -float(runtime_params["sma50_trend_weight"])
            ),
        }] if sma50 is not None else []),
        {
            "factor": "SMA 20 trend",
            "rawScore": (
                float(runtime_params["sma20_trend_weight"])
                if price > sma20
                else -float(runtime_params["sma20_trend_weight"])
            ),
        },
    ])

    trend_bonus = finite_or(runtime_params.get("trend_alignment_bonus"), 0.20)
    trend_penalty = finite_or(runtime_params.get("trend_alignment_penalty"), 0.25)
    if sma50 is not None and sma200 is not None:  # needs all three full windows
        if sma20 > sma50 > sma200:
            trend_score = trend_bonus
        elif sma20 < sma50 < sma200:
            trend_score = -trend_bonus
        else:
            trend_score = -trend_penalty
        components.append({"factor": "Trend alignment", "rawScore": trend_score})

    bb_range = max(bb_upper - bb_lower, 0.01)
    bb_position = (price - bb_lower) / bb_range
    bollinger_score = 0.0
    if bb_position < 0.1:
        bollinger_score = float(runtime_params["bollinger_extreme_weight"])
    elif bb_position > 0.9:
        bollinger_score = -float(runtime_params["bollinger_extreme_weight"])
    components.append({"factor": "Bollinger position", "rawScore": bollinger_score})

    support_score = (
        float(runtime_params["support_proximity_weight"])
        if support > 0 and abs(price - support) / support < 0.015
        else 0.0
    )
    resistance_score = (
        -float(runtime_params["resistance_proximity_weight"])
        if resistance > 0 and abs(price - resistance) / resistance < 0.015
        else 0.0
    )
    components.extend([
        {"factor": "Support proximity", "rawScore": support_score},
        {"factor": "Resistance proximity", "rawScore": resistance_score},
    ])

    min_volume_ratio = float(runtime_params["breakout_confirmation_volume_ratio"])
    min_pct_change = float(runtime_params["breakout_confirmation_pct_change"])
    breakout_weight = float(runtime_params["breakout_confirmation_weight"])
    breakout_score = 0.0
    if vol_ratio > min_volume_ratio and pct_change > min_pct_change:
        breakout_score = breakout_weight
    elif vol_ratio > min_volume_ratio and pct_change < -min_pct_change:
        breakout_score = -breakout_weight
    elif vol_ratio < 0.8:
        breakout_score = -breakout_weight * 0.5
    components.append({"factor": "Volume confirmation", "rawScore": breakout_score})

    # Hard cap: no single indicator can contribute more than indicator_single_cap
    # to the composite score in either direction.  This prevents oversold RSI or
    # a Bollinger lower-band touch from overriding a clearly bearish trend.
    cap = finite_or(runtime_params.get("indicator_single_cap"), 0.35)
    for component in components:
        raw = float(component["rawScore"])
        if abs(raw) > cap:
            component["rawScore"] = cap if raw > 0 else -cap

    return components


def derive_signal_from_technicals(
    price: float, rsi: float, macd_hist: float,
    sma20: float, sma50: float, sma200: float,
    bb_upper: float, bb_lower: float,
    support: float, resistance: float,
    vol_ratio: float, pct_change: float,
    params: dict | None = None,
) -> tuple[str, float]:
    runtime_params = get_runtime_params() if params is None else dict(DEFAULT_RUNTIME_PARAMS) | params
    components = _technical_score_components(
        price, rsi, macd_hist, sma20, sma50, sma200,
        bb_upper, bb_lower, support, resistance, vol_ratio, pct_change,
        runtime_params,
    )
    score = sum(float(component["rawScore"]) for component in components)

    # Map composite score → signal + confidence
    breakout_threshold = float(runtime_params["breakout_score_threshold"])
    buy_threshold = float(runtime_params["buy_score_threshold"])
    sell_threshold = float(runtime_params["sell_score_threshold"])
    book_profit_threshold = float(runtime_params["book_profit_watch_score_threshold"])
    if score >= breakout_threshold:
        return "BREAKOUT", _actionable_confidence(score, buy_threshold, breakout_threshold, components)
    if score >= buy_threshold:
        return "BUY", _actionable_confidence(score, buy_threshold, breakout_threshold, components)
    if score >= float(runtime_params["buy_watch_score_threshold"]):
        return "BUY WATCH",          min(0.78, 0.44 + score * 0.05)
    if score >= float(runtime_params["watch_score_threshold"]):
        return "WATCH",              min(0.60, 0.34 + score * 0.04)
    if score >= float(runtime_params["watch_negative_score_threshold"]):
        return "WATCH",              max(0.20, 0.34 - abs(score) * 0.04)
    if score >= book_profit_threshold:
        return "BOOK PROFIT WATCH",  min(0.78, 0.44 + abs(score) * 0.05)
    if score >= sell_threshold:
        return "SELL", _actionable_confidence(score, book_profit_threshold, sell_threshold, components)
    return "BREAKDOWN", _actionable_confidence(score, book_profit_threshold, sell_threshold, components)


# ─── Strategy crossover detector ─────────────────────────────────────────────

def _detect_crossovers_from_df(df: "pd.DataFrame", lookback_bars: int = 3) -> list[dict]:
    """
    Run 6 strategy detectors on an already-fetched OHLCV DataFrame and return any
    crossover events that occurred in the last `lookback_bars` daily candles.
    """
    if not _pd_available:
        return []
    try:
        close = df["Close"]
        high  = df["High"]
        low   = df["Low"]
        n     = len(close)
        if n < 30:
            return []

        dates = [str(t.date()) for t in close.index]
        fresh: list[dict] = []
        start = max(1, n - lookback_bars)

        # RSI series — shared by strategies 3 and 5
        delta  = close.diff()
        from src.services import wilder_indicators as _wi
        rsi_s  = _wi.rsi(close, 14)  # Wilder (C-003)

        def _rv(i: int) -> float:
            # Undefined RSI (warm-up or flat window) is NaN: it satisfies no crossing test below.
            v = rsi_s.iloc[i]
            return float(v) if v == v else float("nan")

        # ── Strategy 1: EMA 9/21 Crossover ───────────────────────────
        ema9  = close.ewm(span=9,  adjust=False).mean()
        ema21 = close.ewm(span=21, adjust=False).mean()
        for i in range(start, n):
            if ema9.iloc[i-1] <= ema21.iloc[i-1] and ema9.iloc[i] > ema21.iloc[i]:
                fresh.append({"strategyId": "ema_cross", "strategy": "EMA Crossover (9/21)",
                              "signal": "BUY",  "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": "9-EMA crossed above 21-EMA"})
            elif ema9.iloc[i-1] >= ema21.iloc[i-1] and ema9.iloc[i] < ema21.iloc[i]:
                fresh.append({"strategyId": "ema_cross", "strategy": "EMA Crossover (9/21)",
                              "signal": "SELL", "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": "9-EMA crossed below 21-EMA"})

        # ── Strategy 2: MACD Signal Cross ────────────────────────────
        ema12   = close.ewm(span=12, adjust=False).mean()
        ema26   = close.ewm(span=26, adjust=False).mean()
        macd_l  = ema12 - ema26
        macd_sl = macd_l.ewm(span=9, adjust=False).mean()
        for i in range(start, n):
            if macd_l.iloc[i-1] <= macd_sl.iloc[i-1] and macd_l.iloc[i] > macd_sl.iloc[i]:
                fresh.append({"strategyId": "macd_cross", "strategy": "MACD Signal Cross",
                              "signal": "BUY",  "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": "MACD crossed above signal line"})
            elif macd_l.iloc[i-1] >= macd_sl.iloc[i-1] and macd_l.iloc[i] < macd_sl.iloc[i]:
                fresh.append({"strategyId": "macd_cross", "strategy": "MACD Signal Cross",
                              "signal": "SELL", "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": "MACD crossed below signal line"})

        # ── Strategy 3: RSI Extreme Exit ─────────────────────────────
        for i in range(start, n):
            rp, rc = _rv(i - 1), _rv(i)
            if rp < 30 and rc >= 30:
                fresh.append({"strategyId": "rsi_ema", "strategy": "RSI Extremes + EMA50",
                              "signal": "BUY",  "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": f"RSI exited oversold ({rc:.1f})"})
            elif rp > 70 and rc <= 70:
                fresh.append({"strategyId": "rsi_ema", "strategy": "RSI Extremes + EMA50",
                              "signal": "SELL", "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": f"RSI exited overbought ({rc:.1f})"})

        # ── Strategy 4: Supertrend (10, 3) — numpy arrays to avoid mutation issues
        atr_v  = _wi.atr(high, low, close, 10).to_numpy(dtype=float)  # Wilder ATR(10) (C-003)
        hl2_v  = ((high + low) / 2).to_numpy(dtype=float)
        cl_v   = close.to_numpy(dtype=float)
        upper_v = (hl2_v + 3.0 * atr_v).copy()
        lower_v = (hl2_v - 3.0 * atr_v).copy()
        trend_v = [1] * n
        for i in range(1, n):
            lower_v[i] = max(lower_v[i], lower_v[i-1]) if cl_v[i-1] > lower_v[i-1] else lower_v[i]
            upper_v[i] = min(upper_v[i], upper_v[i-1]) if cl_v[i-1] < upper_v[i-1] else upper_v[i]
            trend_v[i] = (1 if cl_v[i] > upper_v[i] else -1) if trend_v[i-1] == -1 else (-1 if cl_v[i] < lower_v[i] else 1)
        for i in range(start, n):
            if trend_v[i-1] == -1 and trend_v[i] == 1:
                fresh.append({"strategyId": "supertrend", "strategy": "Supertrend (10,3)",
                              "signal": "BUY",  "date": dates[i],
                              "price": round(float(cl_v[i]), 2),
                              "note": "Price crossed above Supertrend line"})
            elif trend_v[i-1] == 1 and trend_v[i] == -1:
                fresh.append({"strategyId": "supertrend", "strategy": "Supertrend (10,3)",
                              "signal": "SELL", "date": dates[i],
                              "price": round(float(cl_v[i]), 2),
                              "note": "Price crossed below Supertrend line"})

        # ── Strategy 5: Golden / Death Cross (EMA 50/200) ────────────
        if n >= 200:  # C-003: EMA200 needs a full window (was n >= 60)
            ema50_s  = close.ewm(span=50,  adjust=False).mean()
            ema200_s = close.ewm(span=200, adjust=False).mean()
            for i in range(start, n):
                r = _rv(i)
                if ema50_s.iloc[i-1] <= ema200_s.iloc[i-1] and ema50_s.iloc[i] > ema200_s.iloc[i] and r > 50:
                    fresh.append({"strategyId": "golden_cross", "strategy": "Golden Cross (EMA 50/200)",
                                  "signal": "BUY",  "date": dates[i],
                                  "price": round(float(close.iloc[i]), 2),
                                  "note": "Golden Cross: EMA50 crossed above EMA200"})
                elif ema50_s.iloc[i-1] >= ema200_s.iloc[i-1] and ema50_s.iloc[i] < ema200_s.iloc[i] and r < 50:
                    fresh.append({"strategyId": "golden_cross", "strategy": "Death Cross (EMA 50/200)",
                                  "signal": "SELL", "date": dates[i],
                                  "price": round(float(close.iloc[i]), 2),
                                  "note": "Death Cross: EMA50 crossed below EMA200"})

        # ── Strategy 6: Bollinger Band Mean Reversion ────────────────
        sma20_s = close.rolling(20).mean()
        std20_s = close.rolling(20).std(ddof=0)
        bb_u_s  = sma20_s + 2 * std20_s
        bb_l_s  = sma20_s - 2 * std20_s
        for i in range(start, n):
            cp, cc = float(close.iloc[i-1]), float(close.iloc[i])
            lp = float(bb_l_s.iloc[i-1]) if bb_l_s.iloc[i-1] == bb_l_s.iloc[i-1] else cc
            lc = float(bb_l_s.iloc[i])   if bb_l_s.iloc[i]   == bb_l_s.iloc[i]   else cc
            up = float(bb_u_s.iloc[i-1]) if bb_u_s.iloc[i-1] == bb_u_s.iloc[i-1] else cc
            uc = float(bb_u_s.iloc[i])   if bb_u_s.iloc[i]   == bb_u_s.iloc[i]   else cc
            if cp <= lp and cc > lc:
                fresh.append({"strategyId": "bb_mean_revert", "strategy": "Bollinger Band Mean Reversion",
                              "signal": "BUY",  "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": "Price bounced off lower Bollinger Band (2σ)"})
            elif cp >= up and cc < uc:
                fresh.append({"strategyId": "bb_mean_revert", "strategy": "Bollinger Band Mean Reversion",
                              "signal": "SELL", "date": dates[i],
                              "price": round(float(close.iloc[i]), 2),
                              "note": "Price rejected at upper Bollinger Band (2σ)"})

        return fresh
    except Exception:
        return []


# ─── Main entry point ─────────────────────────────────────────────────────────

def _yf_fetch_with_retry(yf_sym: str, retries: int = 3) -> "pd.DataFrame":
    """Fetch yfinance history with a global rate-limit circuit breaker.

    When any worker receives a 429 the module-level _YF_RL_UNTIL timestamp is
    set to now + _YF_RL_PAUSE_SECONDS.  Every subsequent call (across all
    threads) waits until that timestamp clears before making a new request.
    This prevents the thundering-herd re-hit that occurs when all parallel scan
    workers catch a 429, individually sleep a few seconds, then all retry at the
    same time and immediately get rate-limited again.
    """
    global _YF_RL_UNTIL
    for attempt in range(retries):
        # Honour the global rate-limit pause before every attempt.
        wait_until = _YF_RL_UNTIL
        remaining = wait_until - time.time()
        if remaining > 0:
            log.debug("yfinance: honouring global RL pause %.0fs for %s", remaining, yf_sym)
            time.sleep(remaining)

        try:
            ticker = yf.Ticker(yf_sym)
            df = ticker.history(period="6mo", interval="1d", auto_adjust=True, timeout=_YF_TIMEOUT)
            return df
        except Exception as exc:
            msg = str(exc).lower()
            is_rl = "too many requests" in msg or "429" in msg or "rate" in msg
            if is_rl:
                with _YF_RL_LOCK:
                    new_until = time.time() + _YF_RL_PAUSE_SECONDS
                    if new_until > _YF_RL_UNTIL:
                        _YF_RL_UNTIL = new_until
                        log.warning(
                            "yfinance: rate-limited — global pause %.0fs for all workers",
                            _YF_RL_PAUSE_SECONDS,
                        )
                if attempt < retries - 1:
                    continue  # next attempt will sleep on the RL timestamp above
            elif attempt < retries - 1 and ("timeout" in msg or "connection" in msg):
                time.sleep(2 ** (attempt + 1))
                continue
            raise
    raise RuntimeError("yfinance: max retries exceeded")


def _dataframe_from_candles(candles: list[dict]) -> "pd.DataFrame":
    rows = []
    for candle in candles:
        rows.append(
            {
                "Date": str(candle.get("date", ""))[:10],
                "Open": float(candle.get("open", 0) or 0),
                "High": float(candle.get("high", 0) or 0),
                "Low": float(candle.get("low", 0) or 0),
                "Close": float(candle.get("close", 0) or 0),
                "Volume": float(candle.get("volume", 0) or 0),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

    df = pd.DataFrame(rows)
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    df = df.dropna(subset=["Date", "Close"])
    df = df.set_index("Date").sort_index()
    return df


def analyze_ticker(symbol: str, exchange: str = "NSE") -> dict:
    """
    Fetch 6-month daily OHLCV for an Indian equity symbol and return a full
    technical analysis dict.  NSE → .NS suffix, BSE → .BO suffix.
    Results are cached for _CACHE_TTL seconds.
    """
    if not _pd_available:
        return {"symbol": symbol, "error": f"pandas not available: {_pd_import_error or _import_error}"}

    cache_key = f"{symbol}:{exchange}"
    cached = _cache_get(cache_key)
    if cached:
        return cached

    try:
        from src.services.data_fetcher import fetch_candles, is_known_missing

        df = _dataframe_from_candles(fetch_candles(symbol))

        # T-933: fetch_candles already probed Yahoo (.NS, .BO, bare) and every other source before writing its no-data
        # marker; re-probing yfinance here cost ~1 s per call on every unknown-symbol lookup.
        if (df is None or len(df) < 20) and _yf_available and not is_known_missing(symbol):
            suffix = ".BO" if str(exchange).upper() == "BSE" else ".NS"
            yf_sym = symbol if ("." in symbol) else f"{symbol}{suffix}"
            df = _yf_fetch_with_retry(yf_sym)

            # .NS fallback only for alpha symbols — numeric BSE codes can never be NSE tickers
            if (df is None or len(df) < 20) and str(exchange).upper() == "BSE" and not symbol.isdigit():
                yf_sym_ns = f"{symbol}.NS"
                try:
                    df = _yf_fetch_with_retry(yf_sym_ns)
                except Exception:
                    pass

        if df is None or len(df) < 20:
            result = {"symbol": symbol, "error": "insufficient_data", "dataPoints": len(df) if df is not None else 0}
            _cache_set(cache_key, result)
            return result

        close = df["Close"]
        high_s = df["High"]
        low_s  = df["Low"]
        vol    = df["Volume"]
        n      = len(close)

        price  = round(float(close.iloc[-1]), 2)
        prev   = round(float(close.iloc[-2]), 2) if n > 1 else price
        pct_ch = round((price - prev) / prev * 100, 2) if prev else 0.0

        rsi                    = _rsi(close)
        weekly_close = close.resample("W-FRI").last().dropna()
        weekly_rsi = _rsi(weekly_close) if len(weekly_close) >= 15 else None
        macd_line, macd_sig, macd_hist = _macd(close)
        bb_upper, bb_mid, bb_lower     = _bollinger(close)
        atr                    = _atr(high_s, low_s, close)

        sma20  = _safe(close.rolling(20).mean())
        # Strict windows (C-003): fewer bars than the period -> None, never a shorter window.
        sma50  = _safe(close.rolling(50).mean()) if n >= 50 else None
        sma200 = _safe(close.rolling(200).mean()) if n >= 200 else None
        ema20  = _safe(close.ewm(span=20, adjust=False).mean())

        vol_avg = float(vol.rolling(20).mean().iloc[-1]) or 1.0
        vol_ratio = round(float(vol.iloc[-1]) / vol_avg, 2)

        level_lookback = min(60, max(1, n - 1))
        if n > 1:
            level_slice_high = high_s.iloc[-(level_lookback + 1):-1]
            level_slice_low = low_s.iloc[-(level_lookback + 1):-1]
        else:
            level_slice_high = high_s.iloc[-1:]
            level_slice_low = low_s.iloc[-1:]
        support, resistance = _resolve_active_levels(price, level_slice_high, level_slice_low)
        high52     = round(float(high_s.max()), 2)
        low52      = round(float(low_s.min()), 2)

        trend = (
            "BULLISH"  if (sma50 is not None and price > sma20 > sma50) else
            "BEARISH"  if (sma50 is not None and price < sma20 < sma50) else
            "SIDEWAYS"
        )
        try:
            runtime_params = get_runtime_params()
        except Exception as exc:
            # Calibration DB contention must never take down ticker analysis.
            log.warning(
                "market_data_service: runtime params unavailable for %s on %s, falling back to defaults (%s)",
                symbol,
                exchange,
                str(exc),
            )
            runtime_params = dict(DEFAULT_RUNTIME_PARAMS)

        signal, confidence = derive_signal_from_technicals(
            price=price, rsi=rsi, macd_hist=macd_hist,
            sma20=sma20, sma50=sma50, sma200=sma200,
            bb_upper=bb_upper, bb_lower=bb_lower,
            support=support, resistance=resistance,
            vol_ratio=vol_ratio, pct_change=pct_ch,
            params=runtime_params,
        )
        score_components = _technical_score_components(
            price, rsi, macd_hist, sma20, sma50, sma200,
            bb_upper, bb_lower, support, resistance, vol_ratio, pct_ch,
            runtime_params,
        )

        # Last 60 close prices for sparkline (enough for a mini chart)
        sparkline = [round(float(v), 2) for v in close.iloc[-60:].tolist()]

        # Today's intraday high/low from the most recent OHLCV candle
        day_high = round(float(high_s.iloc[-1]), 2)
        day_low  = round(float(low_s.iloc[-1]), 2)
        breakout_context = _build_breakout_context(
            close=close,
            high_s=high_s,
            price=price,
            pct_change=pct_ch,
            vol_ratio=vol_ratio,
            day_high=day_high,
            sma20=sma20,
            sma50=sma50,
            runtime_params=runtime_params,
            vol=vol,
        )
        signal, confidence = _finalize_breakout_signal(signal, confidence, breakout_context, runtime_params)
        fresh_crossovers = _detect_crossovers_from_df(df)
        signal, confidence, entry_context = _finalize_entry_signal(
            signal,
            confidence,
            pct_change=pct_ch,
            trend=trend,
            macd_hist=macd_hist,
            fresh_crossovers=fresh_crossovers,
            runtime_params=runtime_params,
            price=price,
            rsi=rsi,
            vol_ratio=vol_ratio,
            support=support,
            resistance=resistance,
            breakout_context=breakout_context,
        )
        confidence, confidence_penalty_reasons, confidence_penalty_amount = _apply_entry_confidence_penalty(
            signal,
            confidence,
            price=price,
            support=support,
            high52=high52,
            rsi=rsi,
            pct_change=pct_ch,
            vol_ratio=vol_ratio,
            breakout_context=breakout_context,
            runtime_params=runtime_params,
        )
        if entry_context.get("eligible"):
            entry_context["confidencePenalty"] = confidence_penalty_amount
            entry_context["confidencePenaltyReasons"] = confidence_penalty_reasons

        result = {
            "symbol":       symbol,
            "exchange":     str(exchange).upper(),
            "fetchedAt":    datetime.now(timezone.utc).isoformat(),
            "dataPoints":   n,
            "avgVolume20d": round(vol_avg, 0),
            "price": {
                "current":        price,
                "prevClose":      prev,
                "pctChange":      pct_ch,
                "dayHigh":        day_high,
                "dayLow":         day_low,
                "high52w":        high52,
                "low52w":         low52,
                "fromHigh52wPct": round((price - high52) / high52 * 100, 2) if high52 else 0.0,
            },
            "indicators": {
                "rsi":         rsi,
                "rsiWeekly":   round(float(weekly_rsi), 2) if weekly_rsi is not None else None,
                "macd":        {"line": macd_line, "signal": macd_sig, "histogram": macd_hist},
                "bollinger":   {"upper": bb_upper,  "mid": bb_mid,     "lower": bb_lower},
                "atr":         atr,
                "sma20":       sma20,
                "sma50":       sma50,
                "sma200":      sma200,
                "ema20":       ema20,
                "volumeRatio": vol_ratio,
            },
            "rsiContexts": {
                "daily": {
                    "timeframe": "1D",
                    "period": 14,
                    "value": rsi,
                    "source": "market_data_service_daily_candles",
                    "asOf": str(close.index[-1].date()),
                },
                "weekly": {
                    "timeframe": "1W",
                    "period": 14,
                    "value": round(float(weekly_rsi), 2) if weekly_rsi is not None else None,
                    "source": "market_data_service_weekly_aggregation",
                    "asOf": str(close.index[-1].date()),
                },
            },
            "levels":          {"support": support, "resistance": resistance},
            "breakoutContext": breakout_context,
            "entryContext":    entry_context,
            "trend":           trend,
            "signal":          signal,
            "confidence":      round(confidence, 4),
            "scoreComponents": score_components,
            "sparkline":       sparkline,
            "freshCrossovers": fresh_crossovers,
        }
        try:
            from src.services.company_research_service import get_evidence_coverage
            # Load yfinance fundamentals to supplement the DB-only research coverage
            yf_fundamentals: dict | None = None
            try:
                from src.services.holding_analysis_service import _load_fundamentals
                yf_fundamentals = _load_fundamentals(symbol, exchange)
            except Exception:
                pass
            result["decisionCoverage"] = get_evidence_coverage(symbol, fundamentals=yf_fundamentals)
        except Exception:
            result["decisionCoverage"] = []
        result["decisionEnvelope"] = build_technical_decision_envelope(result)
        _cache_set(cache_key, result)
        return result

    except Exception as exc:
        # Don't cache errors — allow immediate retry
        log.exception("market_data_service: analysis failed for %s on %s", symbol, exchange)
        return {"symbol": symbol, "error": "analysis_unavailable"}
