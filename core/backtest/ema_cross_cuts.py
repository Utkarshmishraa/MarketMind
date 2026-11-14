"""T-3121: the EMA 9/20 cross on one symbol's bars: candles, closed-bar indicators, cross and pullback events, the forward
walk on the underlying, the condition cuts and the session-clustered tests. RESEARCH ONLY. Pure: bars in, arrays out; no
file, no clock, no network. ``backtest.tools.ema_cross_timeframes_study`` runs it over the recorded ideas (real premiums)
and over the replay bars (underlying only); the two samples are never blended.

Candles come from the repo's resampler (``backtest.core.data.resample``, anchored on the session open of shared.session),
indicators from ``shared.contracts.indicators``, as in ``shared.contracts.setup_evaluator``. Every value at a candle uses that candle
and earlier ones only; a test poisons later bars and gets the same values. A candle counts as closed at open + minutes.

The walk (the T-2759 rule, on 5-minute bars): the signal candle closes, entry at the open of the first bar after it in the
same session, stop 1 ATR(14) of the signal timeframe, target 2 ATR, a bar touching both counts as the stop, else out at the
last bar ending by the plan exit. Result in R (1 R = that ATR), gross; ``net_r`` takes off COST_PCT_OF_SPOT, a yardstick and
not a modelled premium: 0.9 % slippage per side on a premium of about 2 % of spot is 0.036 % of spot, and at delta 0.5 the
underlying has to move twice that, about 0.07 %. UNCALIBRATED.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from statistics import NormalDist

import numpy as np

import shared.session
from shared.contracts.setup_evaluator import crossed, supertrend_timeframe
from backtest.core.data import resample
from shared.contracts import indicators as ind

FAST, SLOW, ATR_N = 9, 20, 14
DEMA_FAST, DEMA_SLOW = 10, 20       # owner, 6 Nov 2026
AVERAGES = {"EMA9/20": {"average": "EMA", "fast": FAST, "slow": SLOW}, "DEMA10/20": {"average": "DEMA", "fast": DEMA_FAST, "slow": DEMA_SLOW}}
LEAD_WINDOW = 6                     # candles: two averages' crosses this close count as the same signal
WHIP_BARS = 5                       # the next cross within this many candles: a whipsaw (an outcome, never a condition)
STOP_ATR, TARGET_ATR = 1.0, 2.0
HORIZON_BARS = (1, 3, 6)            # forward look in candles of the signal timeframe, capped at the plan exit
BASE_MINUTES = 5                    # the walk's bars
OR_MINUTES = 30                     # opening range
PULLBACK_MAX_BARS = 20              # how long after the cross a first touch of the fast EMA still counts
COST_PCT_OF_SPOT = 0.07             # see the module text; UNCALIBRATED
SLOT_SESSIONS, SLOT_MIN_SESSIONS = 10, 5   # the alert filter's usual-volume defaults
SQUEEZE_WINDOW, SQUEEZE_SHARE = 100, 0.25  # Bollinger width in the lowest quarter of its last 100 candles
IST_OFFSET_MINUTES = 330
KIND_CROSS, KIND_PULLBACK = 0, 1
REGIME_CODES = {"TREND_UP": 0, "RANGE": 1, "TREND_DOWN": 2}


def to_day(day: date) -> int:
    return (day - date(1970, 1, 1)).days


def from_day(number: int) -> date:
    return date(1970, 1, 1) + timedelta(days=int(number))


_OPENS: dict[int, int] = {}


def session_open_minute(day: int) -> int:
    """Minute of the IST day the session opens (shared.session, the one owner of market hours)."""
    hit = _OPENS.get(day)
    if hit is None:
        start = shared.session.fetch_start(from_day(day)).astimezone(shared.session.IST)
        hit = _OPENS[day] = start.hour * 60 + start.minute
    return hit


def _floats(values) -> np.ndarray:
    return np.array(values, dtype=float)


def stamps(bars: list) -> tuple[np.ndarray, np.ndarray]:
    """(minutes since 1970 UTC of each bar's open, IST day number)."""
    ts = np.array([int(b.ts.timestamp()) // 60 for b in bars], dtype=np.int64)
    return ts, (ts + IST_OFFSET_MINUTES) // 1440


def clock(minutes: np.ndarray) -> np.ndarray:
    """IST minute of the day of a minutes-since-1970 stamp."""
    return (minutes + IST_OFFSET_MINUTES) % 1440


def slot_ratios(day: np.ndarray, minute: np.ndarray, volume: np.ndarray, tf: int, sessions: int = SLOT_SESSIONS,
                least: int = SLOT_MIN_SESSIONS) -> np.ndarray:
    """Each candle's volume over its usual at that time of day: ``shared.contracts.slot_volume`` read as arrays (the same slot over
    the last ``sessions`` earlier sessions that traded at all, at least ``least`` of them holding the slot; a test pins
    the two equal). NaN when unknown."""
    out = np.full(len(day), np.nan)
    have = np.unique(day[volume > 0])
    if not have.size:
        return out
    rank = np.searchsorted(have, day)
    slot = minute // tf
    traded = np.isin(day, have)
    for s in np.unique(slot):
        where = np.nonzero(slot == s)[0]
        kept = where[traded[where]]
        r = rank[kept]
        totals = np.concatenate(([0.0], np.cumsum(volume[kept])))
        asked = rank[where]
        lo, hi = np.searchsorted(r, asked - sessions, "left"), np.searchsorted(r, asked, "left")
        count, total = hi - lo, totals[hi] - totals[lo]
        ok = (count >= least) & (total > 0)
        out[where[ok]] = volume[where[ok]] / (total[ok] / count[ok])
    return out


def _squeeze(width: np.ndarray) -> np.ndarray:
    """1 when the width is in the lowest SQUEEZE_SHARE of the SQUEEZE_WINDOW candles before it, 0 when not, NaN unknown."""
    out = np.full(len(width), np.nan)
    if len(width) <= SQUEEZE_WINDOW:
        return out
    past = np.lib.stride_tricks.sliding_window_view(width, SQUEEZE_WINDOW)[:-1]
    now = width[SQUEEZE_WINDOW:]
    share = (past < now[:, None]).sum(axis=1) / SQUEEZE_WINDOW
    known = ~(np.isnan(past).any(axis=1) | np.isnan(now))
    out[SQUEEZE_WINDOW:][known] = (share[known] <= SQUEEZE_SHARE).astype(float)
    return out


@dataclass
class Frame:
    """One symbol's closed candles of one timeframe with their indicators, all as arrays of one length."""
    tf: int
    ts: np.ndarray
    close_at: np.ndarray
    day: np.ndarray
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray
    fast: np.ndarray
    slow: np.ndarray
    atr: np.ndarray
    rsi: np.ndarray
    hist: np.ndarray
    st7: np.ndarray
    st10: np.ndarray
    adx: np.ndarray
    vwap: np.ndarray
    rvol: np.ndarray
    squeeze: np.ndarray
    dema_fast: np.ndarray
    dema_slow: np.ndarray


def with_average(fr: Frame, name: str) -> Frame:
    """The same candles with the named average's two lines as fast and slow; the indicators stay as they are."""
    return fr if name == "EMA9/20" else replace(fr, fast=fr.dema_fast, slow=fr.dema_slow)


def build_frame(bars: list, tf: int) -> Frame:
    rows = resample(bars, tf)
    ts, day = stamps(rows)
    h, l, c = [b.high for b in rows], [b.low for b in rows], [b.close for b in rows]
    v = [float(b.volume or 0) for b in rows]
    _, _, hist = ind.macd(c)
    mid, up, lo = ind.bollinger(c)
    mid_a = _floats(mid)
    with np.errstate(invalid="ignore", divide="ignore"):
        width = (_floats(up) - _floats(lo)) / mid_a
    volume = _floats(v)
    return Frame(tf, ts, ts + tf, day, _floats([b.open for b in rows]), _floats(h), _floats(l), _floats(c), volume,
                 _floats(ind.ema(c, FAST)), _floats(ind.ema(c, SLOW)), _floats(ind.atr(h, l, c, ATR_N)), _floats(ind.rsi(c, ATR_N)),
                 _floats(hist), _floats(ind.supertrend(h, l, c, 7, 3.0)[1]), _floats(ind.supertrend(h, l, c, 10, 3.0)[1]),
                 _floats(ind.adx(h, l, c, ATR_N)), _floats(ind.session_vwap(h, l, c, v, [int(d) for d in day])),
                 slot_ratios(day, clock(ts), volume, tf), _squeeze(width), _floats(ind.dema(c, DEMA_FAST)), _floats(ind.dema(c, DEMA_SLOW)))


@dataclass
class Days:
    """Per-session facts of one symbol, each known at or before the moment it is read."""
    days: np.ndarray
    open: np.ndarray
    prev_close: np.ndarray
    orh: np.ndarray
    orl: np.ndarray
    open_minute: np.ndarray
    daily_sign: np.ndarray      # +1 / -1: the previous session's close above / below its daily EMA(SLOW); NaN unknown


def build_days(bars: list) -> Days:
    ts, day = stamps(bars)
    high, low = _floats([b.high for b in bars]), _floats([b.low for b in bars])
    opens, closes = _floats([b.open for b in bars]), _floats([b.close for b in bars])
    days, first = np.unique(day, return_index=True)
    ends = np.append(first[1:], len(day))
    open_minute = np.array([session_open_minute(int(d)) for d in days], dtype=np.int64)
    minute = clock(ts)
    orh, orl = np.full(len(days), np.nan), np.full(len(days), np.nan)
    for k, (a, b) in enumerate(zip(first, ends)):
        n = int(np.searchsorted(minute[a:b], open_minute[k] + OR_MINUTES, "left"))
        if n:
            orh[k], orl[k] = high[a:a + n].max(), low[a:a + n].min()
    last = closes[ends - 1]
    prev_close = np.concatenate(([np.nan], last[:-1]))
    line = _floats(ind.ema(list(last), SLOW))
    sign = np.sign(last - line)
    daily_sign = np.concatenate(([np.nan], sign[:-1]))
    return Days(days, opens[first], prev_close, orh, orl, open_minute, daily_sign)


class Reference:
    """NIFTY's move since its open at any moment, from its bars closed by that moment."""

    def __init__(self, bars: list) -> None:
        ts, self.day = stamps(bars)
        self.closed = ts + BASE_MINUTES
        self.c = _floats([b.close for b in bars])
        self.facts = build_days(bars)

    def since_open(self, at: np.ndarray, day: np.ndarray) -> np.ndarray:
        j = np.searchsorted(self.closed, at, "right") - 1
        out = np.full(len(at), np.nan)
        good = (j >= 0) & (self.day[np.maximum(j, 0)] == day)
        k = np.searchsorted(self.facts.days, day[good])
        out[good] = (self.c[j[good]] / self.facts.open[k] - 1) * 100
        return out


def crosses(fr: Frame) -> tuple[np.ndarray, np.ndarray]:
    """Candle indexes of (bullish, bearish) crosses: ``setup_evaluator.crossed``, the one definition, on closed candles."""
    d = fr.fast - fr.slow
    before, now = d[:-1], d[1:]
    with np.errstate(invalid="ignore"):
        up, down = crossed(1, before, now), crossed(-1, before, now)
    return np.nonzero(up)[0] + 1, np.nonzero(down)[0] + 1


def pullbacks(fr: Frame, up: np.ndarray, down: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(candle, direction) of the first candle after each cross that touches the fast EMA, closes on the trend side of the
    slow EMA with the fast still that side, within PULLBACK_MAX_BARS and before the next cross. Decided on closed candles."""
    every = np.sort(np.concatenate((up, down)))
    out, sides = [], []
    for side, starts in ((1, up), (-1, down)):
        for c in starts:
            k = int(np.searchsorted(every, c, "right"))
            stop = int(every[k]) if k < len(every) else len(fr.c)
            a, b = c + 1, min(stop, c + 1 + PULLBACK_MAX_BARS)
            if a >= b:
                continue
            touch = fr.l[a:b] <= fr.fast[a:b] if side > 0 else fr.h[a:b] >= fr.fast[a:b]
            kept = touch & (side * (fr.c[a:b] - fr.slow[a:b]) > 0) & (side * (fr.fast[a:b] - fr.slow[a:b]) > 0)
            at = int(kept.argmax())
            if kept[at]:
                out.append(a + at)
                sides.append(side)
    order = np.argsort(out) if out else []
    return np.array(out, dtype=np.int64)[order], np.array(sides, dtype=np.int64)[order]


@dataclass
class Base:
    """The walk's bars."""
    ts: np.ndarray
    day: np.ndarray
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray


def build_base(bars: list) -> Base:
    ts, day = stamps(bars)
    return Base(ts, day, _floats([b.open for b in bars]), _floats([b.high for b in bars]), _floats([b.low for b in bars]),
                _floats([b.close for b in bars]))


def walk(base: Base, close_at: np.ndarray, day: np.ndarray, atr: np.ndarray, dirs: np.ndarray, tf: int,
         exit_minute: int) -> dict[str, np.ndarray]:
    """The forward result of each signal. ``valid`` is False when no bar of the session follows the signal candle before
    the plan exit. Reads only bars opened at or after the signal candle's close."""
    m = len(close_at)
    out = {name: np.full(m, np.nan, dtype=float) for name in
           ("r", "hit1", "hit2", "stopped", "mfe", "mae", "entry", "feod", *(f"f{h}" for h in HORIZON_BARS))}
    entries = np.searchsorted(base.ts, close_at, "left")
    n = len(base.ts)
    good = (entries < n) & np.isfinite(atr) & (atr > 0)
    good[good] = base.day[entries[good]] == day[good]
    day_end = (day * 1440 - IST_OFFSET_MINUTES + exit_minute) - BASE_MINUTES   # the open of the last bar ending by the exit
    lasts = np.searchsorted(base.ts, day_end, "right") - 1
    good &= lasts >= entries
    H, L, C, O = base.h, base.l, base.c, base.o
    for k in np.nonzero(good)[0]:
        s, t, d, a = int(entries[k]), int(lasts[k]) + 1, int(dirs[k]), float(atr[k])
        en = float(O[s])
        fav = (H[s:t] - en) if d > 0 else (en - L[s:t])
        adv = (en - L[s:t]) if d > 0 else (H[s:t] - en)
        size = t - s
        stop_hit, t1_hit, t2_hit = adv >= STOP_ATR * a, fav >= a, fav >= TARGET_ATR * a
        i_stop = int(stop_hit.argmax()) if stop_hit.any() else size
        i_t1 = int(t1_hit.argmax()) if t1_hit.any() else size
        i_t2 = int(t2_hit.argmax()) if t2_hit.any() else size
        end = d * (float(C[t - 1]) - en) / a
        out["entry"][k] = en
        out["feod"][k] = end
        out["mfe"][k], out["mae"][k] = float(fav.max()) / a, float(adv.max()) / a
        out["stopped"][k] = float(i_stop < size and i_stop <= i_t2)
        out["hit1"][k] = float(i_t1 < size and i_t1 < i_stop)
        out["hit2"][k] = float(i_t2 < size and i_t2 < i_stop)
        out["r"][k] = -STOP_ATR if out["stopped"][k] else TARGET_ATR if out["hit2"][k] else end
    idx = np.nonzero(good)[0]
    for h in HORIZON_BARS:
        j = np.searchsorted(base.ts, close_at[idx] + h * tf, "left") - 1
        j = np.minimum(np.maximum(j, entries[idx]), lasts[idx])
        out[f"f{h}"][idx] = dirs[idx] * (C[j] - O[entries[idx]]) / atr[idx]
    out["valid"] = good
    return out


def cross_times(fr: Frame, up: np.ndarray, down: np.ndarray) -> dict[int, np.ndarray]:
    return {1: fr.close_at[up], -1: fr.close_at[down]}


def supertrend_read(frames: dict[int, Frame], tf: int, idx: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(7,3 and 10,3 direction) at candle ``idx`` of ``tf``, on the owner's floor: below it, the last candle of the floor's
    timeframe closed by then; NaN when none has."""
    fr, reader = frames[tf], frames[supertrend_timeframe(tf)]
    if reader is fr:
        return fr.st7[idx], fr.st10[idx]
    j = np.searchsorted(reader.close_at, fr.close_at[idx], "right") - 1
    at = np.maximum(j, 0)
    return np.where(j >= 0, reader.st7[at], np.nan), np.where(j >= 0, reader.st10[at], np.nan)


def nearest_lead(idx: np.ndarray, other: np.ndarray, window: int = LEAD_WINDOW) -> np.ndarray:
    """Candles from the nearest of ``other`` to each of ``idx``, within ``window``: + when ``other`` came first; NaN none."""
    out = np.full(len(idx), np.nan)
    if not len(other) or not len(idx):
        return out
    pos = np.searchsorted(other, idx)
    before, after = other[np.maximum(pos - 1, 0)], other[np.minimum(pos, len(other) - 1)]
    gap_before, gap_after = idx - before, after - idx
    gap_before = np.where(pos > 0, gap_before, 10 ** 9)
    gap_after = np.where(pos < len(other), gap_after, 10 ** 9)
    lead = np.where(gap_before <= gap_after, gap_before, -gap_after)
    return np.where(np.abs(lead) <= window, lead.astype(float), np.nan)


def whipsawed(idx: np.ndarray, every_cross: np.ndarray, bars: int = WHIP_BARS) -> np.ndarray:
    """1 when the next cross of the same average comes within ``bars`` candles. Reads the future on purpose: an outcome."""
    pos = np.searchsorted(every_cross, idx, "right")
    has = pos < len(every_cross)
    gap = np.where(has, every_cross[np.minimum(pos, max(len(every_cross) - 1, 0))] - idx, 10 ** 9) if len(every_cross) else np.full(len(idx), 10 ** 9)
    return (gap <= bars).astype(float)


def features(frames: dict[int, Frame], tf: int, idx: np.ndarray, dirs: np.ndarray, facts: Days, nifty: Reference | None,
             others: dict[int, dict[int, np.ndarray]], every_cross: np.ndarray, view: Frame | None = None) -> dict[str, np.ndarray]:
    """What was known when candle ``idx`` of ``tf`` closed, signed so that + means with the direction of the signal. ``frames``
    holds every timeframe of the symbol; ``others``: timeframe -> direction -> close times of that timeframe's crosses;
    ``every_cross``: this frame's cross indexes sorted; ``view``: the candles with the average in use (default the EMA)."""
    fr, hour = view if view is not None else frames[tf], frames.get(60)
    st7, st10 = supertrend_read(frames, tf, idx)
    day, at, c, a = fr.day[idx], fr.close_at[idx], fr.c[idx], fr.atr[idx]
    k = np.searchsorted(facts.days, day)
    since = (c / facts.open[k] - 1) * 100
    pos = np.searchsorted(every_cross, idx, "left")
    has_prev = pos > 0
    prev = every_cross[np.maximum(pos - 1, 0)] if len(every_cross) else np.zeros(len(idx), dtype=np.int64)
    age = np.where(has_prev, idx - prev, np.nan)
    first = ~has_prev | (fr.day[prev] != day)
    nifty_since = nifty.since_open(at, day) if nifty is not None else np.full(len(idx), np.nan)
    mins = clock(at) - facts.open_minute[k]
    out = {"mins": mins, "weekday": (day + 3) % 7, "nifty": dirs * nifty_since, "gap": dirs * (facts.open[k] / facts.prev_close[k] - 1) * 100,
           "age": age, "first": first.astype(float), "dist": np.abs(c - fr.fast[idx]) / a, "rvol": fr.rvol[idx],
           "vwap": dirs * np.sign(c - fr.vwap[idx]), "adx": fr.adx[idx], "adx_slope": fr.adx[idx] - fr.adx[np.maximum(idx - 3, 0)],
           "st7": dirs * st7, "st10": dirs * st10, "daily": dirs * facts.daily_sign[k],
           "rsi": np.where(dirs > 0, fr.rsi[idx], 100 - fr.rsi[idx]), "macd": dirs * np.sign(fr.hist[idx]),
           "squeeze": fr.squeeze[np.maximum(idx - 1, 0)], "rs": dirs * (since - nifty_since)}
    known = mins >= OR_MINUTES
    beyond = np.where(dirs > 0, c > facts.orh[k], c < facts.orl[k]).astype(float)
    out["orb"] = np.where(known & np.isfinite(facts.orh[k]), beyond, np.nan)
    if hour is not None and fr.tf < hour.tf:
        j = np.searchsorted(hour.close_at, at, "right") - 1
        sign = np.sign(hour.c[np.maximum(j, 0)] - hour.slow[np.maximum(j, 0)])
        out["htf"] = np.where(j >= 0, dirs * sign, np.nan)
    else:
        out["htf"] = np.full(len(idx), np.nan)
    multi = np.zeros(len(idx))
    for other_tf, sides in others.items():
        if other_tf == fr.tf:
            continue
        for side, times in sides.items():
            mine = dirs == side
            if len(times) and mine.any():
                j = np.searchsorted(times, at[mine], "right") - 1
                multi[np.nonzero(mine)[0][(j >= 0) & (times[np.maximum(j, 0)] > at[mine] - other_tf)]] += 1
    out["multi"] = multi
    return out


def _bins(x: np.ndarray, edges: tuple, labels: tuple[str, ...]) -> tuple[np.ndarray, tuple[str, ...]]:
    """Code = how many edges are at or below x (so a value on an edge goes up); -1 when unknown."""
    codes = np.digitize(x, edges).astype(np.int8)
    codes[np.isnan(x)] = -1
    return codes, labels


def _flag(x: np.ndarray, yes: str, no: str, above: float = 0.0) -> tuple[np.ndarray, tuple[str, ...]]:
    """Code 0 (``no``) at or below ``above``, 1 (``yes``) over it, -1 when unknown."""
    return _bins(np.where(x == above, above - 1e-9, x), (above,), (no, yes))


# Every cut and level, in report order. The thresholds are round starting values fixed before any result was read.
CUT_LEVELS: dict[str, tuple[str, ...]] = {
    "time of day": ("first 45 min", "10:00-11:30", "11:30-13:30", "13:30-14:30", "after 14:30"),
    "day of week": ("Mon", "Tue", "Wed", "Thu", "Fri"),
    "days to expiry": ("0-1", "2-3", "4-7", "8+"),
    "NIFTY today vs the trade": ("against >=0.5 %", "against 0.15-0.5 %", "flat", "with 0.15-0.5 %", "with >=0.5 %"),
    "VIX, previous close": ("<14", "14-18", "18-24", "24+"),
    "gap at the open": ("against >=0.5 %", "no gap", "with >=0.5 %"),
    "trend age, bars since last cross": ("up to 3", "4-10", "11-30", "over 30"),
    "cross of the day": ("later", "first"),
    "price from fast EMA, ATR": ("<0.25", "0.25-0.5", "0.5-1", "1+"),
    "volume vs usual at this time": ("<1x", "1-1.5x", "1.5-2.5x", "2.5x+"),
    "VWAP": ("wrong side", "right side"),
    "ADX": ("<20", "20-30", "30+"),
    "ADX slope, 3 bars": ("falling", "rising"),
    "Supertrend 7,3": ("against", "with"),
    "Supertrend 10,3": ("against", "with"),
    "1-hour EMA trend": ("against", "with"),
    "daily EMA trend": ("against", "with"),
    "RSI, mirrored for a fall": ("<50", "50-70", ">70"),
    "MACD histogram": ("against", "with"),
    "Bollinger squeeze before": ("no", "yes"),
    "strength vs NIFTY": ("weaker", "stronger"),
    "opening range": ("not beyond", "beyond"),
    "other timeframes crossing": ("alone", "one more", "two or more"),
    "NIFTY daily regime": ("TREND_UP", "RANGE", "TREND_DOWN"),
}


def cuts(ev: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Cut name -> code per event (index into CUT_LEVELS[name]; -1 unknown)."""
    open_gone = ev["mins"].astype(float)
    regime = ev["regime"].astype(float)
    regime = np.where(regime < 0, np.nan, regime)
    dte = ev["dte"].astype(float)
    dte = np.where(dte < 0, np.nan, dte)
    return {
        "time of day": _bins(open_gone, (45.0, 135.0, 255.0, 315.0 + 1e-6), ())[0],
        "day of week": ev["weekday"].astype(np.int8),
        "days to expiry": _bins(dte, (2.0, 4.0, 8.0), ())[0],
        "NIFTY today vs the trade": _bins(ev["nifty"], (-0.5 + 1e-9, -0.15 + 1e-9, 0.15, 0.5), ())[0],
        "VIX, previous close": _bins(ev["vix"], (14.0, 18.0, 24.0), ())[0],
        "gap at the open": _bins(ev["gap"], (-0.5 + 1e-9, 0.5), ())[0],
        "trend age, bars since last cross": _bins(ev["age"], (4.0, 11.0, 31.0), ())[0],
        "cross of the day": _flag(ev["first"], "first", "later", 0.5)[0],
        "price from fast EMA, ATR": _bins(ev["dist"], (0.25, 0.5, 1.0), ())[0],
        "volume vs usual at this time": _bins(ev["rvol"], (1.0, 1.5, 2.5), ())[0],
        "VWAP": _flag(ev["vwap"], "right side", "wrong side")[0],
        "ADX": _bins(ev["adx"], (20.0, 30.0), ())[0],
        "ADX slope, 3 bars": _flag(ev["adx_slope"], "rising", "falling")[0],
        "Supertrend 7,3": _flag(ev["st7"], "with", "against")[0],
        "Supertrend 10,3": _flag(ev["st10"], "with", "against")[0],
        "1-hour EMA trend": _flag(ev["htf"], "with", "against")[0],
        "daily EMA trend": _flag(ev["daily"], "with", "against")[0],
        "RSI, mirrored for a fall": _bins(ev["rsi"], (50.0, 70.0 + 1e-9), ())[0],
        "MACD histogram": _flag(ev["macd"], "with", "against")[0],
        "Bollinger squeeze before": _flag(ev["squeeze"], "yes", "no", 0.5)[0],
        "strength vs NIFTY": _flag(ev["rs"], "stronger", "weaker")[0],
        "opening range": _flag(ev["orb"], "beyond", "not beyond", 0.5)[0],
        "other timeframes crossing": _bins(ev["multi"], (1.0, 2.0), ())[0],
        "NIFTY daily regime": _bins(regime, (1.0, 2.0), ())[0],
    }


# The favourable reading of each condition: name -> (cut, levels that pass). A pair is two of these together.
CONDITIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "ADX>=20": ("ADX", ("20-30", "30+")), "ADX rising": ("ADX slope, 3 bars", ("rising",)),
    "ST7,3 with": ("Supertrend 7,3", ("with",)), "ST10,3 with": ("Supertrend 10,3", ("with",)),
    "1h EMA with": ("1-hour EMA trend", ("with",)), "daily EMA with": ("daily EMA trend", ("with",)),
    "RSI 50-70": ("RSI, mirrored for a fall", ("50-70",)), "MACD with": ("MACD histogram", ("with",)),
    "squeeze": ("Bollinger squeeze before", ("yes",)), "stronger than NIFTY": ("strength vs NIFTY", ("stronger",)),
    "beyond opening range": ("opening range", ("beyond",)), "VWAP right side": ("VWAP", ("right side",)),
    "NIFTY with": ("NIFTY today vs the trade", ("with 0.15-0.5 %", "with >=0.5 %")),
    "volume>=1.5x": ("volume vs usual at this time", ("1.5-2.5x", "2.5x+")), "first cross": ("cross of the day", ("first",)),
    "near fast EMA": ("price from fast EMA, ATR", ("<0.25", "0.25-0.5")), "another TF crossing": ("other timeframes crossing", ("one more", "two or more")),
}


def condition_mask(codes: dict[str, np.ndarray], name: str) -> tuple[np.ndarray, np.ndarray]:
    """(passes, known) of one condition."""
    cut, passing = CONDITIONS[name]
    labels = CUT_LEVELS[cut]
    code = codes[cut]
    return np.isin(code, [labels.index(p) for p in passing]), code >= 0


def net_r(r: np.ndarray, atr_pct: np.ndarray) -> np.ndarray:
    return r - COST_PCT_OF_SPOT / atr_pct


class Cell:
    """One sample's values and session codes; each test is on session sums, so a session's events count as one bet."""

    def __init__(self, y: np.ndarray, day: np.ndarray) -> None:
        self.y = y
        self.days, self.code = np.unique(day, return_inverse=True)
        self.g = len(self.days)

    def sums(self, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        code = self.code[mask]
        return np.bincount(code, self.y[mask], minlength=self.g), np.bincount(code, minlength=self.g).astype(float)

    def mean(self, mask: np.ndarray | None = None) -> dict:
        mask = np.ones(len(self.y), dtype=bool) if mask is None else mask
        s, n = self.sums(mask)
        total = n.sum()
        if not total:
            return {"n": 0, "sessions": 0}
        m = s.sum() / total
        used = int((n > 0).sum())
        se = float(np.sqrt(((s - m * n) ** 2).sum() * used / max(used - 1, 1)) / total)
        return {"n": int(total), "sessions": used, "mean": float(m), "se": se, "p": two_sided(m, se)}

    def lift(self, a: np.ndarray, b: np.ndarray) -> dict:
        """Mean of ``a`` minus mean of ``b``, the same sessions' events being correlated (cluster-robust, linearised)."""
        s1, n1 = self.sums(a)
        s0, n0 = self.sums(b)
        t1, t0 = n1.sum(), n0.sum()
        if not t1 or not t0:
            return {"n": int(t1), "sessions": int((n1 > 0).sum()), "other_n": int(t0), "diff": None, "p": None}
        m1, m0 = s1.sum() / t1, s0.sum() / t0
        e = (s1 - m1 * n1) / t1 - (s0 - m0 * n0) / t0
        used = int(((n1 + n0) > 0).sum())
        se = float(np.sqrt((e ** 2).sum() * used / max(used - 1, 1)))
        diff = float(m1 - m0)
        return {"n": int(t1), "sessions": int((n1 > 0).sum()), "other_n": int(t0), "mean": float(m1), "other_mean": float(m0),
                "diff": diff, "se": se, "p": two_sided(diff, se)}


def two_sided(value: float, se: float) -> float | None:
    if not se:
        return None
    return float(2 * (1 - NormalDist().cdf(abs(value / se))))


def session_bootstrap(y: np.ndarray, day: np.ndarray, draws: int = 2000, seed: int = 3121) -> tuple[float, float] | None:
    """95 % interval of the mean, resampling whole sessions."""
    cell = Cell(y, day)
    if cell.g < 2:
        return None
    s, n = cell.sums(np.ones(len(y), dtype=bool))
    weights = np.random.default_rng(seed).multinomial(cell.g, np.full(cell.g, 1 / cell.g), size=draws)
    means = (weights @ s) / np.maximum(weights @ n, 1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def win_line(y: np.ndarray, day: np.ndarray, draws: int = 1000) -> dict:
    """Trades, win rate (net result above zero) with its interval over whole sessions, average win, average loss, net R."""
    if not len(y):
        return {"n": 0}
    wins = y > 0
    ci = session_bootstrap(wins.astype(float), day, draws)
    net = session_bootstrap(y.astype(float), day, draws)
    return {"n": int(len(y)), "sessions": int(len(np.unique(day))), "win_pct": round(float(wins.mean()) * 100, 1),
            "win_ci": [round(ci[0] * 100, 1), round(ci[1] * 100, 1)] if ci else None,
            "avg_win": round(float(y[wins].mean()), 3) if wins.any() else None,
            "avg_loss": round(float(y[~wins].mean()), 3) if (~wins).any() else None,
            "net_r": round(float(y.mean()), 3), "net_ci": [round(net[0], 3), round(net[1], 3)] if net else None}


CANNOT_TELL, NOT_HELD, HOLDS, HOLDS_AND_PAYS = "CANNOT TELL", "DID NOT HOLD", "HOLDS", "HOLDS AND PAYS"


def enough(line: dict, min_n: int, min_sessions: int) -> bool:
    return line.get("n", 0) >= min_n and line.get("sessions", 0) >= min_sessions


def judge(early: dict, late: dict, early_q: float | None, late_q: float | None, q: float, min_n: int, min_sessions: int) -> str:
    """The one verdict of a condition. CANNOT TELL: below the stated minimum in either window. HOLDS: better than the rest
    of its cell in both, each surviving the correction. HOLDS AND PAYS: also above zero after costs in both."""
    if not enough(early, min_n, min_sessions) or not enough(late, min_n, min_sessions):
        return CANNOT_TELL
    passed = (early.get("diff") or 0) > 0 and (late.get("diff") or 0) > 0 and early_q is not None and early_q <= q \
        and late_q is not None and late_q <= q
    if not passed:
        return NOT_HELD
    return HOLDS_AND_PAYS if early["mean"] > 0 and late["mean"] > 0 else HOLDS
