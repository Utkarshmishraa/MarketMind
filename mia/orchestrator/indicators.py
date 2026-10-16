from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from orchestrator.candles import Candle

# T-369 (audit C-007): config/indicators.yaml `minimum_candles` is the warm-up gate of the technical snapshot. It is
# read once; a missing or malformed block fails closed (ImportError-like ValueError at first use), never silently.
_INDICATORS_CONFIG = Path(__file__).resolve().parent.parent / "config" / "indicators.yaml"
_MINIMUM_KEYS = ("EMA_20", "EMA_50", "EMA_200", "SUPERTREND", "RSI", "BOLLINGER_BANDS")
_minimum_candles: dict[str, int] | None = None


def minimum_candles() -> dict[str, int]:
    """`minimum_candles` from config/indicators.yaml (bars a 5m/15m indicator needs before it is trusted)."""
    global _minimum_candles
    if _minimum_candles is None:
        import yaml
        data = yaml.safe_load(_INDICATORS_CONFIG.read_text(encoding="utf-8")) or {}
        block = data.get("minimum_candles") if isinstance(data, dict) else None
        if not isinstance(block, dict):
            raise ValueError(f"{_INDICATORS_CONFIG} has no minimum_candles block (T-369 warm-up gate)")
        parsed: dict[str, int] = {}
        for key in _MINIMUM_KEYS:
            value = block.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"indicators.yaml minimum_candles.{key} must be a positive integer, got {value!r}")
            parsed[key] = value
        _minimum_candles = parsed
    return _minimum_candles


# ─── VWAP ─────────────────────────────────────────────────────────────────────

def vwap(candles: list[Candle]) -> float | None:
    """Volume-weighted average price using typical price (H+L+C)/3."""
    total_vol = sum(c.volume for c in candles)
    if total_vol == 0:
        return None
    return (
        sum(((c.high + c.low + c.close) / 3.0) * c.volume for c in candles)
        / total_vol
    )


def vwap_bands(
    candles: list[Candle],
    multipliers: tuple[float, ...] = (1.0, 2.0),
) -> dict[str, float | None]:
    """Return VWAP plus upper/lower standard deviation bands."""
    def _key(m: float) -> str:
        return str(int(m)) if m == int(m) else str(m)

    result: dict[str, float | None] = {"vwap": None}
    for m in multipliers:
        k = _key(m)
        result[f"upper_{k}"] = None
        result[f"lower_{k}"] = None

    total_vol = sum(c.volume for c in candles)
    if total_vol == 0:
        return result

    v = (
        sum(((c.high + c.low + c.close) / 3.0) * c.volume for c in candles)
        / total_vol
    )
    # Volume-weighted variance for std-dev bands
    variance = (
        sum(c.volume * (((c.high + c.low + c.close) / 3.0) - v) ** 2 for c in candles)
        / total_vol
    )
    sigma = math.sqrt(variance)

    result["vwap"] = v
    for m in multipliers:
        k = _key(m)
        result[f"upper_{k}"] = v + m * sigma
        result[f"lower_{k}"] = v - m * sigma

    return result


# ─── EMA ──────────────────────────────────────────────────────────────────────

def ema(candles: list[Candle], period: int) -> float | None:
    if len(candles) < period:
        return None
    closes = [c.close for c in candles]
    alpha = 2.0 / (period + 1)
    current = sum(closes[:period]) / period
    for price in closes[period:]:
        current = alpha * price + (1.0 - alpha) * current
    return current


def ema_series(candles: list[Candle], period: int) -> list[float]:
    """Returns EMA value for every candle (nan for early candles)."""
    n = len(candles)
    result = [float("nan")] * n
    if n < period:
        return result
    closes = [c.close for c in candles]
    alpha = 2.0 / (period + 1)
    seed = sum(closes[:period]) / period
    result[period - 1] = seed
    current = seed
    for i in range(period, n):
        current = alpha * closes[i] + (1.0 - alpha) * current
        result[i] = current
    return result


# ─── ATR ──────────────────────────────────────────────────────────────────────

def true_range(candles: list[Candle]) -> list[float]:
    """TR = max(H-L, |H-PrevC|, |L-PrevC|) for each candle. First candle = H-L."""
    if not candles:
        return []
    trs = [candles[0].high - candles[0].low]
    for i in range(1, len(candles)):
        prev_c = candles[i - 1].close
        tr = max(
            candles[i].high - candles[i].low,
            abs(candles[i].high - prev_c),
            abs(candles[i].low - prev_c),
        )
        trs.append(tr)
    return trs


def atr(candles: list[Candle], period: int = 14) -> float | None:
    """Wilder's ATR: seed with SMA of first `period` TR, then Wilder smoothing."""
    if len(candles) < period:
        return None
    trs = true_range(candles)
    current = sum(trs[:period]) / period
    for tr in trs[period:]:
        current = (current * (period - 1) + tr) / period
    return current


def atr_series(candles: list[Candle], period: int = 14) -> list[float | None]:
    n = len(candles)
    result: list[float | None] = [None] * n
    if n < period:
        return result
    trs = true_range(candles)
    seed = sum(trs[:period]) / period
    result[period - 1] = seed
    current = seed
    for i in range(period, n):
        current = (current * (period - 1) + trs[i]) / period
        result[i] = current
    return result


# ─── Supertrend ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SupertrendPoint:
    candle_index: int
    value: float
    direction: int   # 1 = bullish (price above ST), -1 = bearish
    crossover: bool  # True on the candle where direction changed


def supertrend_series(
    candles: list[Candle],
    period: int = 7,
    multiplier: float = 3.0,
) -> list[SupertrendPoint | None]:
    """Return a SupertrendPoint (or None) for each candle."""
    n = len(candles)
    result: list[SupertrendPoint | None] = [None] * n

    first_atr_idx = period - 1
    # Expose results only from period*2 so Wilder ATR is adequately warmed up
    first_valid_idx = period * 2

    if n <= first_valid_idx:
        return result

    atr_vals = atr_series(candles, period)

    final_upper = [0.0] * n
    final_lower = [0.0] * n
    direction = [0] * n

    # Seed bands at the first candle that has a valid ATR
    atr0 = atr_vals[first_atr_idx]
    if atr0 is None:
        return result

    hl2_seed = (candles[first_atr_idx].high + candles[first_atr_idx].low) / 2.0
    final_upper[first_atr_idx] = hl2_seed + multiplier * atr0
    final_lower[first_atr_idx] = hl2_seed - multiplier * atr0
    # Initial direction: bullish if close is above the lower band, else bearish
    direction[first_atr_idx] = (
        1 if candles[first_atr_idx].close >= final_lower[first_atr_idx] else -1
    )

    for i in range(first_atr_idx + 1, n):
        atr_i = atr_vals[i]
        if atr_i is None:
            direction[i] = direction[i - 1]
            final_upper[i] = final_upper[i - 1]
            final_lower[i] = final_lower[i - 1]
            continue

        hl2_i = (candles[i].high + candles[i].low) / 2.0
        basic_upper = hl2_i + multiplier * atr_i
        basic_lower = hl2_i - multiplier * atr_i

        prev_close = candles[i - 1].close
        prev_fu = final_upper[i - 1]
        prev_fl = final_lower[i - 1]

        # Ratchet: upper band only narrows; lower band only rises
        final_upper[i] = (
            min(basic_upper, prev_fu) if prev_close <= prev_fu else basic_upper
        )
        final_lower[i] = (
            max(basic_lower, prev_fl) if prev_close >= prev_fl else basic_lower
        )

        # T-875: the flip compares the close with the CURRENT final band (Seban's definition, TradingView ta.supertrend;
        # replay_lab/tools/user_conditions_study.py), not the previous bar's band, which flipped late or not at all when
        # the band had just tightened and the close sat between the two
        prev_dir = direction[i - 1]
        if prev_dir == -1 and candles[i].close > final_upper[i]:
            direction[i] = 1
        elif prev_dir == 1 and candles[i].close < final_lower[i]:
            direction[i] = -1
        else:
            direction[i] = prev_dir

        if i >= first_valid_idx:
            st_value = final_lower[i] if direction[i] == 1 else final_upper[i]
            result[i] = SupertrendPoint(
                candle_index=i,
                value=st_value,
                direction=direction[i],
                crossover=direction[i] != direction[i - 1],
            )

    return result


def supertrend(
    candles: list[Candle],
    period: int = 7,
    multiplier: float = 3.0,
) -> SupertrendPoint | None:
    """Return the latest Supertrend value. Returns None if insufficient data."""
    for pt in reversed(supertrend_series(candles, period, multiplier)):
        if pt is not None:
            return pt
    return None


# ─── RSI ──────────────────────────────────────────────────────────────────────

def rsi_series(candles: list[Candle], period: int = 14) -> list[float | None]:
    n = len(candles)
    result: list[float | None] = [None] * n
    # Need at least period+1 candles to produce period deltas and seed the averages
    if n <= period:
        return result

    closes = [c.close for c in candles]
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, n):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    def _rsi_value(ag: float, al: float) -> float:
        if al == 0.0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + ag / al)

    # First RSI corresponds to candle index `period` (using deltas[0..period-1])
    result[period] = _rsi_value(avg_gain, avg_loss)

    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        result[i] = _rsi_value(avg_gain, avg_loss)

    return result


def rsi(candles: list[Candle], period: int = 14) -> float | None:
    """Wilder's RSI. Returns None if insufficient data."""
    for val in reversed(rsi_series(candles, period)):
        if val is not None:
            return val
    return None


# ─── Bollinger Bands ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class BollingerPoint:
    middle: float
    upper: float
    lower: float
    percent_b: float   # (price - lower) / (upper - lower)
    bandwidth: float   # (upper - lower) / middle


def bollinger_bands(
    candles: list[Candle],
    period: int = 20,
    std_dev: float = 2.0,
) -> BollingerPoint | None:
    if len(candles) < period:
        return None
    closes = [c.close for c in candles[-period:]]
    middle = sum(closes) / period
    # Population std dev (not sample) — Bollinger's original specification
    variance = sum((c - middle) ** 2 for c in closes) / period
    sigma = math.sqrt(variance)
    upper = middle + std_dev * sigma
    lower = middle - std_dev * sigma
    price = candles[-1].close
    band_width = upper - lower
    percent_b = (price - lower) / band_width if band_width != 0.0 else 0.5
    bandwidth = band_width / middle if middle != 0.0 else 0.0
    return BollingerPoint(
        middle=middle,
        upper=upper,
        lower=lower,
        percent_b=percent_b,
        bandwidth=bandwidth,
    )


# ─── Rate of Change ───────────────────────────────────────────────────────────

def roc(candles: list[Candle], period: int = 14) -> float | None:
    """Rate of change: (close - close[n periods ago]) / close[n periods ago] * 100"""
    if len(candles) <= period:
        return None
    past_close = candles[-(period + 1)].close
    if past_close == 0.0:
        return None
    return (candles[-1].close - past_close) / past_close * 100.0


# ─── Aggregate Snapshot ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class TechnicalSnapshot:
    timestamp: datetime
    instrument: str
    interval: str
    close: float
    vwap: float | None
    vwap_upper_1: float | None
    vwap_lower_1: float | None
    vwap_upper_2: float | None
    vwap_lower_2: float | None
    ema_20: float | None
    ema_50: float | None   # T-875: EMA50 (standard 20/50/200 alignment), was the owner-specified EMA44
    ema_200: float | None
    atr: float | None
    atr_pct: float | None          # atr / close * 100
    supertrend_value: float | None
    supertrend_direction: int | None    # 1 bullish, -1 bearish
    supertrend_crossover: bool | None
    rsi: float | None
    bollinger_middle: float | None
    bollinger_upper: float | None
    bollinger_lower: float | None
    bollinger_percent_b: float | None
    roc_14: float | None
    candle_count: int
    sufficient_data: bool              # True when every indicators.yaml minimum_candles gate is met (T-369)


def compute_snapshot(
    candles: list[Candle],
    instrument: str,
    session_candles: list[Candle] | None = None,
) -> TechnicalSnapshot | None:
    """Compute all indicators and return a snapshot. Returns None if fewer than 5 candles.

    T-369 warm-up gate (audit C-007): an indicator is None, never a partial value, until the candle list holds at
    least config/indicators.yaml `minimum_candles[<indicator>]` CLOSED candles. The EMA/RSI/ATR maths is a continuous
    recursion over the whole list (SMA seed at the oldest bar), so callers must pass the full retained history
    (CandleManager.closed_history), never a trailing window.
    """
    if len(candles) < 5:
        return None
    n = len(candles)
    need = minimum_candles()

    vwap_src = session_candles if session_candles is not None else candles
    vwap_data = vwap_bands(vwap_src)

    ema_20_val = ema(candles, 20) if n >= need["EMA_20"] else None
    ema_50_val = ema(candles, 50) if n >= need["EMA_50"] else None
    ema_200_val = ema(candles, 200) if n >= need["EMA_200"] else None

    atr_val = atr(candles, 14)
    st = supertrend(candles, 7, 3.0) if n >= need["SUPERTREND"] else None
    rsi_val = rsi(candles, 14) if n >= need["RSI"] else None
    bb = bollinger_bands(candles, 20, 2.0) if n >= need["BOLLINGER_BANDS"] else None
    roc_val = roc(candles, 14)

    last = candles[-1]
    atr_pct = (
        atr_val / last.close * 100.0
        if atr_val is not None and last.close != 0.0
        else None
    )

    return TechnicalSnapshot(
        timestamp=last.close_time,
        instrument=instrument,
        interval=last.interval,
        close=last.close,
        vwap=vwap_data.get("vwap"),
        vwap_upper_1=vwap_data.get("upper_1"),
        vwap_lower_1=vwap_data.get("lower_1"),
        vwap_upper_2=vwap_data.get("upper_2"),
        vwap_lower_2=vwap_data.get("lower_2"),
        ema_20=ema_20_val,
        ema_50=ema_50_val,
        ema_200=ema_200_val,
        atr=atr_val,
        atr_pct=atr_pct,
        supertrend_value=st.value if st is not None else None,
        supertrend_direction=st.direction if st is not None else None,
        supertrend_crossover=st.crossover if st is not None else None,
        rsi=rsi_val,
        bollinger_middle=bb.middle if bb is not None else None,
        bollinger_upper=bb.upper if bb is not None else None,
        bollinger_lower=bb.lower if bb is not None else None,
        bollinger_percent_b=bb.percent_b if bb is not None else None,
        roc_14=roc_val,
        candle_count=len(candles),
        sufficient_data=n >= max(need.values()),
    )
