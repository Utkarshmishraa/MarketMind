"""The numeric facts at a 20 EMA pullback (T-3207, owner 7 Nov 2026): one definition for the model bench's history
(backtest.tools.pullback_model_bench), its replay of live triggers and the trades service's live read. Pure numpy: no clock
of its own (time left comes from the caller, which reads shared.session), no network, no service imports.

Every value is known at the moment of the read: the line and ATR of the last closed candle, the price at that moment, the
forming candle's reach so far, closed days and closed weeks only. Mirrored for falls, so each value reads "the good way is up".
"""
from __future__ import annotations

from datetime import date
from typing import NamedTuple

import numpy as np

from shared.contracts import indicators

FEATURES = ("depth_atr", "close_vs_line", "closed_back", "vol_log_ratio", "vol_missing", "minutes_left", "sqrt_left", "trend_age", "trend_gap",
            "ema_slope", "daily_gap", "daily_same", "weekly_gap", "weekly_same", "nifty_same", "nifty_dist", "nifty_day_pct", "atr_bp",
            "day_atr_pct", "gap", "to_year_extreme", "from_year_opposite", "rsi", "is_short")
F = {name: k for k, name in enumerate(FEATURES)}
TIME_LEFT_UNIT = 375.0   # the unit "time left" was fitted in (minutes per unit); a model constant, not a session rule: time left comes from shared.session


class Bars(NamedTuple):
    t: np.ndarray   # minutes: date ordinal x 1440 + minute of the day, IST
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray


def bars_of(rows: list[tuple]) -> Bars | None:
    if not rows:
        return None
    a = np.array(rows, dtype=np.float64)
    a = a[np.argsort(a[:, 0], kind="stable")]
    return Bars(a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5])


def series(values: list) -> np.ndarray:
    return np.array(values, dtype=np.float64)


def run_length(mask: np.ndarray) -> np.ndarray:
    """How many bars in a row ``mask`` has held, this one included; 0 where it does not hold."""
    index = np.arange(len(mask))
    return index - np.maximum.accumulate(np.where(mask, -1, index))


def frame_context(b: Bars) -> dict[str, np.ndarray]:
    """The line, ATR, RSI and trend of each bar, from that bar and earlier only (shared.contracts.indicators, as live)."""
    closes, highs, lows = b.c.tolist(), b.h.tolist(), b.l.tolist()
    e20, e50 = series(indicators.ema(closes, 20)), series(indicators.ema(closes, 50))
    earlier = np.full(len(e20), np.nan)
    earlier[5:] = e20[:-5]
    with np.errstate(invalid="ignore"):
        up, down = (e20 > e50) & (e20 > earlier), (e20 < e50) & (e20 < earlier)
    return {"e20": e20, "e50": e50, "earlier": earlier, "atr": series(indicators.atr(highs, lows, closes, 14)), "rsi": series(indicators.rsi(closes, 14)),
            "up": up, "down": down, "age_up": run_length(up), "age_down": run_length(down)}


class DayTable(NamedTuple):
    days: np.ndarray    # ordinals, closed sessions
    close: np.ndarray
    atr: np.ndarray
    e20: np.ndarray
    high_year: np.ndarray
    low_year: np.ndarray
    vol20: np.ndarray
    week_keys: np.ndarray
    week_close: np.ndarray
    week_e20: np.ndarray


def week_key(ordinal: int) -> int:
    year, week, _ = date.fromordinal(int(ordinal)).isocalendar()
    return year * 100 + week


def day_table(days: np.ndarray, high: np.ndarray, low: np.ndarray, close: np.ndarray) -> DayTable:
    n = len(days)
    atr = series(indicators.atr(high.tolist(), low.tolist(), close.tolist(), 14))
    e20 = series(indicators.ema(close.tolist(), 20))
    high_year, low_year, vol20 = np.full(n, np.nan), np.full(n, np.nan), np.full(n, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        logs = np.r_[np.nan, np.diff(np.log(np.where(close > 0, close, np.nan)))]
    for i in range(n):
        if i >= 59:
            high_year[i], low_year[i] = high[max(0, i - 249):i + 1].max(), low[max(0, i - 249):i + 1].min()
        if i >= 20:
            vol20[i] = float(np.nanstd(logs[i - 19:i + 1])) * np.sqrt(252.0)
    keys = np.array([week_key(d) for d in days], dtype=np.int64)
    week_keys, reversed_first = np.unique(keys[::-1], return_index=True)
    last_of_week = n - 1 - reversed_first
    week_close = close[last_of_week]
    return DayTable(days, close, atr, e20, high_year, low_year, vol20, week_keys, week_close, series(indicators.ema(week_close.tolist(), 20)))


def day_facts(table: DayTable, session_ord: np.ndarray, session_open: np.ndarray, price: np.ndarray, sign: int) -> dict[str, np.ndarray]:
    """Facts of the closed days before each session, and of its open. The session's own high, low and close are never read."""
    prev = np.searchsorted(table.days, session_ord, side="left") - 1
    has = prev >= 5
    p = np.where(has, prev, 0)
    atr = np.where(has, table.atr[p], np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        daily_gap = sign * (table.close[p] - table.e20[p]) / atr
        moving = sign * (table.e20[p] - table.e20[np.maximum(p - 5, 0)]) > 0
        extreme, opposite = (table.high_year[p], table.low_year[p]) if sign > 0 else (table.low_year[p], table.high_year[p])
        keys = np.array([week_key(d) for d in session_ord], dtype=np.int64)
        w = np.searchsorted(table.week_keys, keys, side="left") - 1
        known = w >= 19
        wi = np.where(known, w, 0)
        weekly_gap = np.where(known, sign * (table.week_close[wi] - table.week_e20[wi]) / atr, np.nan)
        return {"daily_gap": daily_gap, "daily_same": np.where(np.isfinite(daily_gap), ((daily_gap > 0) & moving).astype(float), np.nan),
                "weekly_gap": weekly_gap, "weekly_same": np.where(np.isfinite(weekly_gap), (weekly_gap > 0).astype(float), np.nan),
                "gap": sign * (session_open - table.close[p]) / atr, "day_atr_pct": atr / price * 100,
                "to_year_extreme": np.log1p(np.maximum(sign * (extreme - price) / atr, 0)),
                "from_year_opposite": np.log1p(np.maximum(sign * (price - opposite) / atr, 0)), "day_atr": atr, "vol20": np.where(has, table.vol20[p], np.nan)}


class Market(NamedTuple):
    t: np.ndarray
    c: np.ndarray
    e20: np.ndarray
    atr: np.ndarray
    up: np.ndarray
    down: np.ndarray
    day_open: np.ndarray
    table: DayTable | None


def market_of(b: Bars, table: DayTable | None = None) -> Market:
    """NIFTY's bars as the market facts read them; its day table from its own bars unless one is given."""
    frame = frame_context(b)
    days = b.t // 1440
    unique, first = np.unique(days, return_index=True)
    if table is None:
        last = np.r_[first[1:] - 1, len(days) - 1]
        table = day_table(unique, np.array([b.h[s:e + 1].max() for s, e in zip(first, last)]), np.array([b.l[s:e + 1].min() for s, e in zip(first, last)]), b.c[last])
    return Market(b.t, b.c, frame["e20"], frame["atr"], frame["up"], frame["down"], b.o[first][np.searchsorted(unique, days)], table)


def market_facts(m: Market, bar_open: np.ndarray, sign: int) -> dict[str, np.ndarray]:
    """NIFTY at its last bar opened at or before ``bar_open`` (a bar closing with this one, or earlier)."""
    j = np.searchsorted(m.t, bar_open, side="right") - 1
    has = j >= 0
    k = np.where(has, j, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        same = np.where(has, (m.up if sign > 0 else m.down)[k].astype(float), np.nan)
        dist = np.where(has, sign * (m.c[k] - m.e20[k]) / m.atr[k], np.nan)
        day = np.where(has, sign * (m.c[k] - m.day_open[k]) / m.day_open[k] * 100, np.nan)
    return {"nifty_same": same, "nifty_dist": dist, "nifty_day_pct": day}


def assemble(*, sign: int, line: np.ndarray, atr: np.ndarray, reach: np.ndarray, price: np.ndarray, minutes_left: np.ndarray, vol_recent: np.ndarray,
             vol_prior: np.ndarray, age: np.ndarray, e20: np.ndarray, e50: np.ndarray, e20_before: np.ndarray, rsi: np.ndarray,
             day: dict[str, np.ndarray], market: dict[str, np.ndarray]) -> np.ndarray:
    """The fact matrix, mirrored for falls. ``reach``: the bar's extreme towards the line; ``price``: the price known at this moment;
    both unmirrored. ``minutes_left``: of this session, from the caller's session answer."""
    n = len(line)
    out = np.full((n, len(FEATURES)), np.nan, dtype=np.float32)
    with np.errstate(invalid="ignore", divide="ignore"):
        left = np.maximum(minutes_left, 0.0)
        vol_ok = (vol_recent > 0) & (vol_prior > 0)
        out[:, F["depth_atr"]] = np.maximum(sign * (line - reach) / atr, 0.0)
        out[:, F["close_vs_line"]] = sign * (price - line) / atr
        out[:, F["closed_back"]] = (sign * (price - line) > 0).astype(float)
        out[:, F["vol_log_ratio"]] = np.where(vol_ok, np.log(np.where(vol_ok, vol_recent / np.where(vol_ok, vol_prior, 1.0), 1.0)), np.nan)
        out[:, F["vol_missing"]] = (~vol_ok).astype(float)
        out[:, F["minutes_left"]] = left / TIME_LEFT_UNIT
        out[:, F["sqrt_left"]] = np.sqrt(left / TIME_LEFT_UNIT)
        out[:, F["trend_age"]] = np.log1p(age)
        out[:, F["trend_gap"]] = sign * (e20 - e50) / atr
        out[:, F["ema_slope"]] = sign * (e20 - e20_before) / atr
        out[:, F["atr_bp"]] = np.log(atr / price * 1e4)
        out[:, F["rsi"]] = (rsi if sign > 0 else 100.0 - rsi) / 100.0
    out[:, F["is_short"]] = float(sign < 0)
    for key in ("daily_gap", "daily_same", "weekly_gap", "weekly_same", "day_atr_pct", "gap", "to_year_extreme", "from_year_opposite"):
        out[:, F[key]] = day[key]
    for key in ("nifty_same", "nifty_dist", "nifty_day_pct"):
        out[:, F[key]] = market[key]
    return out


def at_trigger(*, direction: int, line: float, atr: float, price: float, reach: tuple[float, float] | None, minutes_left: float, bars: Bars,
               frame: dict[str, np.ndarray], k: int, table: DayTable, market: Market, market_bar_open: int, session_ord: int, session_open: float,
               no_volume: bool = False) -> np.ndarray:
    """One live trigger as facts: the last closed candle ``k``'s line and ATR (rule.trigger's), the price now, the forming candle's
    (low, high) so far (None: candle ``k``'s own), volume of closed candles only. ``no_volume``: an index, whose spot has none
    (the history had none either, so a future's volume would be a fact the models never saw)."""
    reach = reach if reach is not None else (float(bars.l[k]), float(bars.h[k]))
    one = lambda v: np.array([v], dtype=np.float64)   # noqa: E731
    day = day_facts(table, np.array([session_ord], dtype=np.int64), one(session_open), one(price), direction)
    nifty = market_facts(market, np.array([market_bar_open]), direction)
    recent = float("nan") if no_volume else float(bars.v[max(k - 2, 0):k + 1].mean())
    prior = float("nan") if no_volume or k < 12 else float(bars.v[k - 12:k - 2].mean())
    return assemble(sign=direction, line=one(line), atr=one(atr), reach=one(reach[0] if direction > 0 else reach[1]), price=one(price),
                    minutes_left=one(minutes_left), vol_recent=one(recent), vol_prior=one(prior),
                    age=one(float((frame["age_up"] if direction > 0 else frame["age_down"])[k])), e20=one(frame["e20"][k]), e50=one(frame["e50"][k]),
                    e20_before=one(frame["e20"][max(k - 5, 0)]), rsi=one(frame["rsi"][k]), day=day, market=nifty)[0]
