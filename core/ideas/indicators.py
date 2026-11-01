from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from shared.contracts import indicators as _mi
from ideas.candles import Candle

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


_supertrend_params: tuple[int, float] | None = None


def supertrend_params() -> tuple[int, float]:
    """T-880: (atr_period, multiplier) of the snapshot's Supertrend from config/indicators.yaml indicators SUPERTREND
    parameters (7 / 3.0 today: MarketMind's own 5-minute trigger setting, no published default behind it, so it is a
    configured choice, UNCALIBRATED, never a code literal). Read once; missing or malformed fails closed (ValueError)."""
    global _supertrend_params
    if _supertrend_params is None:
        import yaml
        data = yaml.safe_load(_INDICATORS_CONFIG.read_text(encoding="utf-8")) or {}
        rows = [r for r in (data.get("indicators") or []) if isinstance(r, dict) and r.get("name") == "SUPERTREND"]
        params = (rows[0].get("parameters") or {}) if rows else {}
        period, mult = params.get("atr_period"), params.get("multiplier")
        if isinstance(period, bool) or not isinstance(period, int) or period < 1 \
                or isinstance(mult, bool) or not isinstance(mult, (int, float)) or mult <= 0:
            raise ValueError(f"{_INDICATORS_CONFIG} indicators SUPERTREND needs atr_period (int) and multiplier (> 0)")
        _supertrend_params = (period, float(mult))
    return _supertrend_params


# T-958: no indicator maths lives here any more. Every number below comes from shared/contracts/indicators.py, the one
# Python implementation (the same functions the signal engine, the ideas engine and the server use).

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
    highs, lows, closes = [c.high for c in candles], [c.low for c in candles], [c.close for c in candles]

    # VWAP over the session candles the caller passes (it does not reset by itself); bands are volume-weighted sd
    vwap_src = session_candles if session_candles is not None else candles
    vs = _mi.vwap_sigma([c.high for c in vwap_src], [c.low for c in vwap_src], [c.close for c in vwap_src],
                        [c.volume for c in vwap_src])
    vwap_val, sigma = vs if vs is not None else (None, None)

    def band(m: float) -> float | None:
        return None if vs is None else vwap_val + m * sigma

    ema_20_val = _mi.ema(closes, 20)[-1] if n >= need["EMA_20"] else None
    ema_50_val = _mi.ema(closes, 50)[-1] if n >= need["EMA_50"] else None
    ema_200_val = _mi.ema(closes, 200)[-1] if n >= need["EMA_200"] else None

    atr_val = _mi.atr(highs, lows, closes, 14)[-1]
    st_line, st_dir, st_cross = (_mi.supertrend(highs, lows, closes, *supertrend_params()) if n >= need["SUPERTREND"]
                                 else ([None], [None], [None]))
    rsi_val = _mi.rsi(closes, 14)[-1] if n >= need["RSI"] else None
    if n >= need["BOLLINGER_BANDS"] and n >= 20:
        bb_mid, bb_up, bb_lo = (v[-1] for v in _mi.bollinger(closes[-20:], 20, 2.0))
        band_width = bb_up - bb_lo
        bb_pct = (closes[-1] - bb_lo) / band_width if band_width != 0.0 else 0.5
    else:
        bb_mid = bb_up = bb_lo = bb_pct = None
    roc_val = _mi.roc(closes, 14)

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
        vwap=vwap_val,
        vwap_upper_1=band(1.0),
        vwap_lower_1=band(-1.0),
        vwap_upper_2=band(2.0),
        vwap_lower_2=band(-2.0),
        ema_20=ema_20_val,
        ema_50=ema_50_val,
        ema_200=ema_200_val,
        atr=atr_val,
        atr_pct=atr_pct,
        supertrend_value=st_line[-1],
        supertrend_direction=st_dir[-1],
        supertrend_crossover=st_cross[-1],
        rsi=rsi_val,
        bollinger_middle=bb_mid,
        bollinger_upper=bb_up,
        bollinger_lower=bb_lo,
        bollinger_percent_b=bb_pct,
        roc_14=roc_val,
        candle_count=len(candles),
        sufficient_data=n >= max(need.values()),
    )
