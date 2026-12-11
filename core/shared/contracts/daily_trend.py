"""NIFTY's daily trend label as of the previous close (T-188): the one market-type rule, read by the backtest's regime cells
and by the live alert hold of a setup that is only live in some market types (ideas.family_standing). Pure."""
from __future__ import annotations

from datetime import date

from shared.contracts.bar import Bar
from shared.contracts.indicators import adx, atr, ema

UNAVAILABLE = "UNAVAILABLE"


def _hlc(bars: list[Bar]) -> tuple[list[float], list[float], list[float]]:
    """Highs, lows, closes for the one shared Wilder ATR (T-3023: no ideas adapter)."""
    return [b.high for b in bars], [b.low for b in bars], [b.close for b in bars]


def before(bars: list[Bar], session: date) -> list[Bar]:
    return [b for b in bars if b.session < session]


def trend(bars_before: list[Bar], config: dict) -> dict:
    """NIFTY (or any index) trend label from ADX + EMA slope in ATR, as of the last bar given."""
    cfg = config["regime"]
    need = max(cfg["adx_period"] * 2, cfg["ema_period"] + cfg["slope_sessions"])
    if len(bars_before) < need:
        return {"trend": UNAVAILABLE, "trend_sign": 0, "adx": None, "ema_slope_atr": None}
    closes = [b.close for b in bars_before]
    line = ema(closes, cfg["ema_period"])
    vol = atr(*_hlc(bars_before), 14)[-1]
    # T-2496: the ONE Wilder ADX (the copy that was here is deleted; T-2495 proved they agree)
    strength = adx([b.high for b in bars_before], [b.low for b in bars_before], closes, cfg["adx_period"])[-1]
    now, then = line[-1], line[-1 - cfg["slope_sessions"]]
    if None in (vol, strength, now, then):    # T-369 warm-up: an unavailable input is never replaced by a number
        return {"trend": UNAVAILABLE, "trend_sign": 0, "adx": None, "ema_slope_atr": None}
    slope = (now - then) / vol if vol > 0 else 0.0
    sign = 0
    if strength >= cfg["adx_trend_min"] and abs(slope) >= cfg["slope_min_atr"]:
        sign = 1 if slope > 0 else -1
    return {"trend": {1: "TREND_UP", -1: "TREND_DOWN", 0: "RANGE"}[sign], "trend_sign": sign,
            "adx": strength, "ema_slope_atr": slope}
