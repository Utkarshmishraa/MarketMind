"""Session regime from daily data as of the previous close (T-188): trend/range, India VIX, daily breadth.

Every value for session S uses daily bars of sessions strictly before S. The labels are features and report
groupings (e.g. outcome rate when an idea is aligned with vs against the daily trend); they gate nothing.
T-225 adds only the symbol-volatility helper (ATR/close percentile), used as a peer bucket by the backtest cache.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import date

from shared.contracts.daily_trend import UNAVAILABLE, _hlc, before, trend
from shared.contracts.indicators import atr, ema
from shared.contracts.bar import Bar


def own_trend_sign(bars_before: list[Bar], config: dict) -> int:
    """+1 close > fast EMA > slow EMA, -1 the mirror, 0 otherwise (as of the last bar given)."""
    cfg = config["regime"]
    if len(bars_before) < cfg["own_ema_slow"]:
        return 0
    closes = [b.close for b in bars_before]
    fast, slow = ema(closes, cfg["own_ema_fast"])[-1], ema(closes, cfg["own_ema_slow"])[-1]
    if fast is None or slow is None:
        return 0
    return 1 if closes[-1] > fast > slow else -1 if closes[-1] < fast < slow else 0


def atr_percentile(bars_before: list[Bar], lookback: int, period: int) -> float | None:
    """Percentile (0..1) of the last ATR(period)/close among the last ``lookback`` such ratios, as of the last bar
    given (T-225 symbol volatility; pass ``before(daily, session)``). None when there are too few bars."""
    if len(bars_before) < period + 1:
        return None
    ratios = [a / b.close for a, b in zip(atr(*_hlc(bars_before), period), bars_before)
              if a is not None and b.close > 0][-lookback:]
    if not ratios:
        return None
    window = sorted(ratios)
    return bisect_left(window, ratios[-1]) / max(len(window) - 1, 1)


def atr_percentile_by_bar(daily: list[Bar], lookback: int, period: int) -> list[float | None]:
    """``atr_percentile(daily[:i + 1], ...)`` for every index i in one pass (ATR is causal). The value at index i
    is the regime input for the session AFTER bar i; callers pick the last bar strictly before their session."""
    out: list[float | None] = []
    valid: list[float] = []
    for i, (bar, value) in enumerate(zip(daily, atr(*_hlc(daily), period))):
        if value is not None and bar.close > 0:
            valid.append(value / bar.close)
        if i + 1 < period + 1 or not valid:
            out.append(None)
            continue
        window = sorted(valid[-lookback:])
        out.append(bisect_left(window, valid[-1]) / max(len(window) - 1, 1))
    return out


def vix_state(vix_daily: list[Bar], session: date, config: dict) -> dict:
    prior = before(vix_daily, session)
    if not prior:
        return {"vix_level": None, "vix_percentile": None, "vix_status": UNAVAILABLE}
    window = sorted(b.close for b in prior[-config["regime"]["vix_percentile_lookback"]:])
    level = prior[-1].close
    pct = bisect_left(window, level) / max(len(window) - 1, 1)
    return {"vix_level": level, "vix_percentile": pct,
            "vix_status": "HIGH_VOL" if pct >= config["regime"]["vix_high_percentile"] else "NORMAL_VOL"}


def daily_breadth(universe_daily: dict[str, list[Bar]], session: date, config: dict) -> dict:
    """Share of the universe whose previous close is above its EMA, and share that advanced that day."""
    period = config["regime"]["breadth_ema"]
    above = advanced = total = 0
    for bars in universe_daily.values():
        prior = before(bars, session)
        if len(prior) < period + 1:
            continue
        total += 1
        above += prior[-1].close > ema([b.close for b in prior], period)[-1]
        advanced += prior[-1].close > prior[-2].close
    if not total:
        return {"daily_breadth_above_ema": None, "daily_advancers": None, "daily_breadth_symbols": 0}
    return {"daily_breadth_above_ema": above / total, "daily_advancers": advanced / total,
            "daily_breadth_symbols": total}


def session_regime(session: date, benchmark_daily: list[Bar], vix_daily: list[Bar],
                   universe_daily: dict[str, list[Bar]], config: dict) -> dict:
    """One regime record per session; label combines trend and volatility (e.g. ``TREND_DOWN|NORMAL_VOL``)."""
    state = trend(before(benchmark_daily, session), config)
    record = {"session": session.isoformat(), "nifty_trend": state["trend"], "nifty_trend_sign": state["trend_sign"],
              "nifty_adx": state["adx"], "nifty_ema_slope_atr": state["ema_slope_atr"],
              **vix_state(vix_daily, session, config), **daily_breadth(universe_daily, session, config)}
    record["regime"] = f"{state['trend']}|{record['vix_status']}"
    return record
