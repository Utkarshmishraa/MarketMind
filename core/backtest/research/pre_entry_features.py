"""Pre-entry features of a stored option-buying trade, computed only from information complete BEFORE the entry instant. RESEARCH ONLY.

Owner, 19 Nov 2026: test the trade outcome against the distance to the broken level, the signal candle's range and volume against their
average, the trend state (EMA 9/20 on 15 and 30 minutes), the gap, the time of day, days to expiry, moneyness, the IV level and percentile, the
VIX, the day of the week, the event day, the prior day's range and the premium level and spread. This module builds each from the stored bars
(``Cache``), never from a bar that closes after ``entry_at`` (no look-ahead: the signal bar is the last bar whose close is at or before the entry
instant). Direction-signed features are positive when the move is IN the trade's direction (CE = up, PE = down).

Proxies, said plainly: the stored row does not keep the level the signal broke. ``dist_ema44`` (distance of the spot from the 44-period EMA of
5-minute closes, the level the 44 EMA family trades), ``dist_range60`` (beyond the first-hour range edge, only once that hour is over) and ``dist_prev_day``
(beyond the prior day's high or low) stand for it; ``entry_spread_pct`` is the measured half-spread the backtest's friction table gives the entry (class x
time x premium band, % of the premium; ``option_charges.friction_for``), known before the entry: the STORED slippage of a trade is NOT used, because
it includes the exit side, which depends on how the trade ended (a stop pays more than a time exit): that would leak the outcome into the feature. ``event_day`` is read from the committed official calendar and exists only for the sessions that calendar
covers (NaN before its first date). Every feature is UNCALIBRATED research.
"""
from __future__ import annotations

import bisect
from datetime import date, datetime
from functools import lru_cache
from typing import Sequence

import numpy as np

import shared.session
from shared.contracts import indicators

TOD_EDGES = ((0, "0-45"), (45, "45-105"), (105, "105-225"), (225, "225-315"), (315, "315+"))   # minutes after the session's own open (UNCALIBRATED)
FAST_BAR_MINUTES = 15
RESAMPLE_MINUTES = {"trend15": FAST_BAR_MINUTES, "trend30": 2 * FAST_BAR_MINUTES}   # feature -> bar length
RANGE_WINDOW = 20     # bars of the signal-candle average
RANGE_FIRST_BARS = 12  # the first 60 minutes of 5-minute bars
EMA_FAST, EMA_SLOW, EMA_LEVEL = 9, 20, 44
VIX_WINDOW = 250      # sessions of the VIX percentile
FEATURES = {   # name -> kind, in the order of the study
    "tod_min": "num", "tod_bucket": "cat", "dow": "cat", "dte_days": "num", "expiry_day": "cat", "moneyness_pct": "num",
    "iv": "num", "vix_prev": "num", "vix_pct": "num", "atr_pct": "num", "gap_pct": "num", "prev_range_pct": "num",
    "sig_range_x": "num", "sig_vol_x": "num", "trend15": "num", "trend30": "num", "dist_ema44": "num", "dist_range60": "num",
    "dist_prev_day": "num", "premium": "num", "entry_spread_pct": "num", "event_day": "cat",
}


def trend_average(values: np.ndarray, period: int) -> np.ndarray:
    """The one EMA of the product (``shared.contracts.indicators.ema``, SMA-seeded) as an array, NaN until it has a full window."""
    return np.array([float("nan") if v is None else v for v in indicators.ema([float(x) for x in values], period)], dtype=float)


@lru_cache(maxsize=None)
def open_minute(day: date) -> int:
    """Minute of the day the session's intraday grid opens, from the one session owner (special sessions included)."""
    opened = shared.session.grid_open(day)
    return opened.hour * 60 + opened.minute


def tod_bucket(minutes_after_open: float) -> str:
    label = TOD_EDGES[0][1]
    for edge, name in TOD_EDGES:
        if minutes_after_open >= edge:
            label = name
    return label


def _epoch(ts) -> float:
    return ts.timestamp()


class Series:
    """One symbol's stored bars as arrays: 5-minute bars, their 15 and 30-minute resamples (EMA 9/20 per completed bucket) and the 5-minute
    EMA 44. Built once per symbol and read for every trade of it."""

    def __init__(self, bars: Sequence, ist) -> None:
        self.ist = ist
        n = len(bars)
        self.t = np.array([_epoch(b.ts) for b in bars], dtype=float)
        self.o = np.array([b.open for b in bars], dtype=float)
        self.h = np.array([b.high for b in bars], dtype=float)
        self.l = np.array([b.low for b in bars], dtype=float)
        self.c = np.array([b.close for b in bars], dtype=float)
        self.v = np.array([b.volume or 0.0 for b in bars], dtype=float)
        local = [b.ts.astimezone(ist) for b in bars]
        self.day = [x.date() for x in local]
        self.minute = np.array([x.hour * 60 + x.minute for x in local], dtype=int)
        self.ema_level = trend_average(self.c, EMA_LEVEL) if n else self.c
        self.resampled = {m: self._resample(m) for m in RESAMPLE_MINUTES.values()}

    def _resample(self, minutes: int) -> dict:
        """Completed ``minutes``-bars anchored at 09:15: (completion epoch, close) with EMA 9 and 20 of the closes."""
        done, close = [], []
        key, last = None, None
        for i in range(len(self.t)):
            k = (self.day[i], (self.minute[i] - open_minute(self.day[i])) // minutes)
            if k != key and key is not None:
                done.append(last[0]); close.append(last[1])
            key = k
            last = (self.t[i] + 300.0, self.c[i])   # the completion of the bucket is the end of its last 5-minute bar
        if key is not None:
            done.append(last[0]); close.append(last[1])
        c = np.array(close, dtype=float)
        return {"done": np.array(done, dtype=float), "ema_f": trend_average(c, EMA_FAST), "ema_s": trend_average(c, EMA_SLOW), "close": c}

    def last_complete(self, entry_epoch: float) -> int:
        """Index of the last 5-minute bar whose close is at or before ``entry_epoch`` (-1 when none)."""
        return int(np.searchsorted(self.t + 300.0, entry_epoch, side="right")) - 1


class Daily:
    """One symbol's (or the VIX's) daily bars by session date."""

    def __init__(self, bars: Sequence) -> None:
        self.day = [b.session if hasattr(b, "session") else b.ts.date() for b in bars]
        self.o = np.array([b.open for b in bars], dtype=float)
        self.h = np.array([b.high for b in bars], dtype=float)
        self.l = np.array([b.low for b in bars], dtype=float)
        self.c = np.array([b.close for b in bars], dtype=float)

    def before(self, session: date) -> int:
        """Index of the last bar strictly before ``session`` (-1 when none)."""
        return bisect.bisect_left(self.day, session) - 1


def entry_spread_pct(symbol: str | None, premium: float, at: datetime) -> float:
    """The measured half-spread of the entry side, % of the premium (friction table cell of the class, time and premium band); NaN when unmeasured."""
    import option_charges
    cell = option_charges.friction_for(symbol, premium, at)
    return float(cell["pct"]) if cell and cell.get("pct") is not None else float("nan")


def event_days(calendar: dict | None) -> tuple[set[str], str | None]:
    """(official event dates, the first date the calendar covers) from config/event_calendar.yaml's parsed ``events``."""
    days = {str(e.get("date")) for e in (calendar or {}).get("events", []) if e.get("date")}
    return days, (min(days) if days else None)


def pre_entry(row: dict, series: Series, daily: Daily | None, vix: Daily | None, events: tuple[set[str], str | None] = (set(), None)) -> dict:
    """The features of one trade row (``row``: a stored trade with ``net_r`` not needed). NaN where a source is missing."""
    nan = float("nan")
    out = {k: (nan if kind == "num" else "NA") for k, kind in FEATURES.items()}
    entry_at = datetime.fromisoformat(row["entry_at"])
    session = date.fromisoformat(row["session"])
    sign = 1.0 if row.get("side") in ("CE", "BUY") else -1.0
    i = series.last_complete(_epoch(entry_at))
    if i < 1 or series.day[i] != session:
        return out
    spot = float(series.c[i])
    local = entry_at.astimezone(series.ist)
    minute = local.hour * 60 + local.minute
    after_open = minute - open_minute(session)
    out["tod_min"] = float(after_open)
    out["tod_bucket"] = tod_bucket(after_open)
    out["dow"] = str(session.weekday())
    expiry = row.get("expiry")
    if expiry:
        dte = (date.fromisoformat(str(expiry)[:10]) - session).days
        out["dte_days"] = float(dte)
        out["expiry_day"] = "1" if dte <= 0 else "0"
    if row.get("strike") and spot > 0:
        out["moneyness_pct"] = sign * (spot - float(row["strike"])) / spot * 100.0   # positive = in the money for the side
    for src, key in (("iv", "iv"), ("atr_percentile", "atr_pct")):
        if row.get(src) is not None:
            out[key] = float(row[src])
    if vix is not None:
        j = vix.before(session)
        if j >= 0:
            out["vix_prev"] = float(vix.c[j])
            window = vix.c[max(0, j - VIX_WINDOW + 1): j + 1]
            if len(window) >= 60:
                out["vix_pct"] = float((window <= vix.c[j]).mean())
    if daily is not None:
        j = daily.before(session)
        if j >= 0 and daily.c[j] > 0:
            prev_close = float(daily.c[j])
            first = next((k for k in range(i, -1, -1) if series.day[k] == session and (k == 0 or series.day[k - 1] != session)), None)
            if first is not None:
                out["gap_pct"] = sign * (float(series.o[first]) / prev_close - 1.0) * 100.0
            out["prev_range_pct"] = (float(daily.h[j]) - float(daily.l[j])) / prev_close * 100.0
            edge = float(daily.h[j]) if sign > 0 else float(daily.l[j])
            out["dist_prev_day"] = sign * (spot - edge) / spot * 100.0
    lo = max(0, i - RANGE_WINDOW)
    if i - lo >= 5:
        rng = (series.h[lo:i] - series.l[lo:i]).mean()
        vol = series.v[lo:i].mean()
        if rng > 0:
            out["sig_range_x"] = float((series.h[i] - series.l[i]) / rng)
        if vol > 0:
            out["sig_vol_x"] = float(series.v[i] / vol)
    for key, minutes in RESAMPLE_MINUTES.items():
        r = series.resampled[minutes]
        k = int(np.searchsorted(r["done"], _epoch(entry_at), side="right")) - 1
        if k >= EMA_SLOW and r["ema_s"][k] > 0:
            out[key] = sign * (r["ema_f"][k] / r["ema_s"][k] - 1.0) * 100.0
    if series.ema_level[i] > 0:
        out["dist_ema44"] = sign * (spot - float(series.ema_level[i])) / spot * 100.0
    start = next((k for k in range(i, -1, -1) if series.day[k] == session and (k == 0 or series.day[k - 1] != session)), None)
    if start is not None and i - start + 1 > RANGE_FIRST_BARS:
        window = slice(start, start + RANGE_FIRST_BARS)
        edge = float(series.h[window].max()) if sign > 0 else float(series.l[window].min())
        out["dist_range60"] = sign * (spot - edge) / spot * 100.0
    entry = row.get("entry")
    if entry:
        out["premium"] = float(entry)
        out["entry_spread_pct"] = entry_spread_pct(row.get("symbol"), float(entry), entry_at)
    days, first_day = events
    if first_day is not None and row["session"] >= first_day:
        out["event_day"] = "1" if row["session"] in days else "0"
    return out
