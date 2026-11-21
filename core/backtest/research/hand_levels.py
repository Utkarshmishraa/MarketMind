"""T-4331 RESEARCH, NOT CERTIFIED: the owner's hand method of marking NIFTY levels, as a pure function. No file, no clock, no
network; every number comes from the ``levels`` block of ``backtest/studies/t4331_hand_levels_preregistration.json`` (passed in as
``cfg``), none is written here.

The owner's words (21 Nov 2026): "I first check yearly, then weekly, then daily and mark the highs and lows"; his screenshots add the
MONTHLY chart (blue levels, with the weekly ones), a 15-minute chart for the day levels (yellow) and chop zones read on 30-minute and
1-hour candles. The marker does that for one trading day D using ONLY bars that completed before D's open (index ``k - 1`` where ``k`` is
the number of daily bars dated before D; intraday bars of earlier sessions only). Moving or deleting any bar of D or later cannot change
D's levels (test: test_t4331_hand_levels.py). His hand marks are never an input.

Rules (exact; the numbers are the pre-registration's):
  DAY rank (1)    fractal swing highs / lows of N sessions each side (a bar whose high is above the N bars before it and at least the N bars
                  after it; lows mirrored), inside the last ``day.lookback_sessions`` completed sessions, known from the close of the Nth bar
                  after the swing; plus the previous session's high and low.
  WEEK rank (2)   the same on completed ISO weeks (a week is complete once D is in a later ISO week), plus the last completed week's high and low.
  MONTH rank (3)  the same on completed calendar months, plus the last completed month's high and low.
  YEAR rank (4)   the previous calendar year's high and low (only when the stored daily history covers that year from its first week) and the
                  high / low of the last ``year.rolling_sessions`` completed sessions (the 52-week extreme).
  Extremes        ``mode`` "wick" = highs and lows; "body" = the larger / smaller of open and close of each bar (the owner reads Heikin Ashi
                  and regular candles, whose levels differ by 6 to 166 points).
  Spacing         the merge distance is read from the owner's screenshots, in percent of the last close, not in points: levels of the higher
                  timeframes (week, month, year) are about 490 to 960 points apart (2 to 4 %), day levels about 250 to 350 (1 to 1.4 %); the
                  defaults are the low end of each range (OWNER: ``htf_pct`` for two higher-timeframe levels, ``day_pct`` when either is a
                  day level). TIGHT (``atr``) = a fraction of the daily ATR(14): the first design, kept as a variant. Of two levels closer
                  than that the higher rank is kept (same rank: the later known, then the lower price). A level farther than ``band_atr``
                  daily ATRs from the last close is dropped; the SAME band and spacing bound the random baseline.
  Confluence      a kept level carries ``conf`` = the number of distinct timeframe ranks that have a raw level within ``confluence_pct`` of it
                  (the owner's 26,355 / 24,237 / 22,105 sit on the monthly AND weekly charts); ``strength`` = rank + ``confluence_rank_bonus``
                  x (conf - 1) orders signals and the MULTI set keeps conf >= 2.
  30m / 1h source ``intra`` levels: swing highs / lows (each side ``each_side`` bars) of the 30-minute or 1-hour bars of the last
                  ``lookback_sessions`` completed sessions, merged at ``merge_atr`` daily ATR, rank DAY.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, replace
from datetime import date

import numpy as np

from shared.contracts import indicators as ind

YEAR, MONTH, WEEK, DAY = 4, 3, 2, 1
RANK_NAMES = {YEAR: "YEAR", MONTH: "MONTH", WEEK: "WEEK", DAY: "DAY"}


@dataclass(frozen=True)
class Level:
    price: float
    kind: str            # "H" a high, "L" a low, "R" random
    rank: int            # YEAR 4 > MONTH 3 > WEEK 2 > DAY 1
    known_on: date       # the session whose close made the level known
    source: str
    conf: int = 1        # distinct timeframe ranks that confirm it


@dataclass
class DailySeries:
    """Completed daily bars (index 0 oldest) and the weekly / monthly bars built from them once."""
    dates: list
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    bh: np.ndarray
    bl: np.ndarray
    atr: np.ndarray
    weeks: list           # [iso key, last session, high, low, body high, body low]
    week_keys: list
    months: list
    month_keys: list


def _group(dates, key_of, h, l, bh, bl) -> list:
    out, key = [], None
    for i, d in enumerate(dates):
        k = key_of(d)
        if k != key:
            out.append([k, d, h[i], l[i], bh[i], bl[i]])
            key = k
        else:
            row = out[-1]
            row[1], row[2], row[3] = d, max(row[2], h[i]), min(row[3], l[i])
            row[4], row[5] = max(row[4], bh[i]), min(row[5], bl[i])
    return out


def daily_series(dates: list, o, h, l, c, atr_period: int) -> DailySeries:
    o, h, l, c = (np.asarray(x, dtype=float) for x in (o, h, l, c))
    a = ind.atr(list(h), list(l), list(c), atr_period)
    atr = np.array([np.nan if v is None else v for v in a], dtype=float)
    bh, bl = np.maximum(o, c), np.minimum(o, c)
    weeks = _group(dates, lambda d: tuple(d.isocalendar())[:2], h, l, bh, bl)
    months = _group(dates, lambda d: (d.year, d.month), h, l, bh, bl)
    return DailySeries(list(dates), o, h, l, c, bh, bl, atr, weeks, [w[0] for w in weeks], months, [m[0] for m in months])


def swings(highs, lows, each_side: int, first: int, last: int) -> list[tuple[int, str]]:
    """(index, "H"|"L") of fractal swings among bars ``first..last`` (all completed). A swing needs ``each_side`` bars after it, so the
    newest bars that cannot be confirmed yet are never a swing."""
    out = []
    n = each_side
    for i in range(max(first, n), last - n + 1):
        if highs[i] > max(highs[i - n:i]) and highs[i] >= max(highs[i + 1:i + n + 1]):
            out.append((i, "H"))
        if lows[i] < min(lows[i - n:i]) and lows[i] <= min(lows[i + 1:i + n + 1]):
            out.append((i, "L"))
    return out


def _timeframe(out: list, rows: list, keys: list, day_key, rank: int, cc: dict, mode: str, label: str) -> None:
    last = bisect_left(keys, day_key) - 1
    if last < 0:
        return
    hi_col, lo_col = (2, 3) if mode == "wick" else (4, 5)
    hi, lo = np.array([r[hi_col] for r in rows]), np.array([r[lo_col] for r in rows])
    n = int(cc["fractal_each_side"])
    for i, kind in swings(hi, lo, n, max(0, last - int(cc["lookback"]) + 1), last):
        out.append(Level(float(hi[i] if kind == "H" else lo[i]), kind, rank, rows[i + n][1], f"{label}_swing"))
    out += [Level(float(hi[last]), "H", rank, rows[last][1], f"last_{label}"), Level(float(lo[last]), "L", rank, rows[last][1], f"last_{label}")]


def raw_levels(series: DailySeries, day: date, cfg: dict, mode: str = "wick") -> tuple[list[Level], int]:
    """(every level known before ``day``'s open, index of the last completed daily bar or -1)."""
    last = bisect_left(series.dates, day) - 1
    if last < 0:
        return [], -1
    out: list[Level] = []
    dates = series.dates
    h, l = (series.h, series.l) if mode == "wick" else (series.bh, series.bl)
    dc = cfg["day"]
    n = int(dc["fractal_each_side"])
    for i, kind in swings(h, l, n, max(0, last - int(dc["lookback_sessions"]) + 1), last):
        out.append(Level(float(h[i] if kind == "H" else l[i]), kind, DAY, dates[i + n], "day_swing"))
    out += [Level(float(h[last]), "H", DAY, dates[last], "prev_day"), Level(float(l[last]), "L", DAY, dates[last], "prev_day")]
    _timeframe(out, series.weeks, series.week_keys, tuple(day.isocalendar())[:2], WEEK, {**cfg["week"], "lookback": cfg["week"]["lookback_weeks"]}, mode, "week")
    _timeframe(out, series.months, series.month_keys, (day.year, day.month), MONTH, {**cfg["month"], "lookback": cfg["month"]["lookback_months"]}, mode, "month")
    yc = cfg["year"]
    year = day.year - 1
    in_year = [i for i, d in enumerate(dates[:last + 1]) if d.year == year]
    if in_year and (in_year[0] > 0 or dates[0] <= date(year, 1, int(yc["covered_from_day"]))):
        top, bottom = max(in_year, key=lambda i: h[i]), min(in_year, key=lambda i: l[i])
        out += [Level(float(h[top]), "H", YEAR, dates[in_year[-1]], "prev_year"), Level(float(l[bottom]), "L", YEAR, dates[in_year[-1]], "prev_year")]
    first = max(0, last - int(yc["rolling_sessions"]) + 1)
    top, bottom = first + int(np.argmax(h[first:last + 1])), first + int(np.argmin(l[first:last + 1]))
    out += [Level(float(h[top]), "H", YEAR, dates[top], "rolling_year"), Level(float(l[bottom]), "L", YEAR, dates[bottom], "rolling_year")]
    return out, last


def spacing_fn(cfg: dict, name: str, pc: float, atr: float):
    """The merge distance of two levels as a function: TIGHT = ``atr`` x the daily ATR; OWNER = percent of the last close by rank class."""
    sp = cfg["spacing"][name]
    if "atr" in sp:
        tol = float(sp["atr"]) * atr
        return lambda a, b: tol
    htf, day = float(sp["htf_pct"]) / 100.0 * pc, float(sp["day_pct"]) / 100.0 * pc
    return lambda a, b: day if min(a.rank, b.rank) == DAY else htf


def merge(levels: list[Level], thr, conf_tol: float = 0.0) -> list[Level]:
    """Greedy: highest rank first (same rank: later known, then lower price); a level within ``thr(a, b)`` of one already kept is merged into
    it. ``conf`` of a kept level = the distinct ranks among the raw levels within ``conf_tol`` of it."""
    kept: list[Level] = []
    for lv in sorted(levels, key=lambda x: (-x.rank, -x.known_on.toordinal(), x.price)):
        if all(abs(lv.price - k.price) > thr(lv, k) for k in kept):
            kept.append(lv)
    out = [replace(k, conf=len({x.rank for x in levels if abs(x.price - k.price) <= conf_tol})) for k in kept]
    return sorted(out, key=lambda x: x.price)


def levels_for(series: DailySeries, day: date, cfg: dict, spacing: str = "OWNER", mode: str = "wick", banded: bool = True) -> dict | None:
    """The hand-method level set of ``day`` from bars completed before its open, or None when the daily history is too short for the ATR.
    {"levels": [Level], "atr": daily ATR, "pc": last completed close, "raw": levels before the merge and band}."""
    raw, last = raw_levels(series, day, cfg, mode)
    if last < 0 or np.isnan(series.atr[last]):
        return None
    atr, pc = float(series.atr[last]), float(series.c[last])
    merged = merge(raw, spacing_fn(cfg, spacing, pc, atr), float(cfg["confluence_pct"]) / 100.0 * pc)
    kept = [lv for lv in merged if abs(lv.price - pc) <= float(cfg["band_atr"]) * atr] if banded else merged
    return {"levels": kept, "atr": atr, "pc": pc, "raw": len(raw)}


def previous_day_levels(series: DailySeries, day: date, cfg: dict) -> dict | None:
    """The naive baseline: the previous session's high and low only (rank DAY), the same band."""
    last = bisect_left(series.dates, day) - 1
    if last < 0 or np.isnan(series.atr[last]):
        return None
    atr, pc = float(series.atr[last]), float(series.c[last])
    lv = [Level(float(series.l[last]), "L", DAY, series.dates[last], "prev_day"), Level(float(series.h[last]), "H", DAY, series.dates[last], "prev_day")]
    return {"levels": [x for x in lv if abs(x.price - pc) <= float(cfg["band_atr"]) * atr], "atr": atr, "pc": pc, "raw": 2}


# ---------------------------------------------------------------------------------------------------------------- 30m / 1h source
@dataclass
class IntraSeries:
    """Completed bars of one size (30 or 60 minutes) with the ordinal of each bar's session, ascending."""
    minutes: int
    h: np.ndarray
    l: np.ndarray
    session_ord: np.ndarray
    sessions: list        # the session dates in order (the run's session list)


def intra_levels(series: IntraSeries, daily: DailySeries, day: date, cfg: dict) -> dict | None:
    """Swing highs / lows of the 30- or 60-minute bars of the last ``lookback_sessions`` completed sessions, merged and banded like the hand set."""
    ic = cfg["intra"]
    last = bisect_left(daily.dates, day) - 1
    if last < 0 or np.isnan(daily.atr[last]):
        return None
    atr, pc = float(daily.atr[last]), float(daily.c[last])
    pos = bisect_left(series.sessions, day)
    first_ord = series.sessions[max(0, pos - int(ic["lookback_sessions"]))].toordinal()
    lo_i, hi_i = int(np.searchsorted(series.session_ord, first_ord, side="left")), int(np.searchsorted(series.session_ord, day.toordinal(), side="left"))
    raw = []
    n = int(ic["each_side"])
    for i, kind in swings(series.h, series.l, n, lo_i, hi_i - 1):
        known = date.fromordinal(int(series.session_ord[min(i + n, hi_i - 1)]))
        raw.append(Level(float(series.h[i] if kind == "H" else series.l[i]), kind, DAY, known, f"swing{series.minutes}m"))
    tol = float(ic["merge_atr"]) * atr
    merged = merge(raw, lambda a, b: tol, 0.0)
    return {"levels": [x for x in merged if abs(x.price - pc) <= float(cfg["band_atr"]) * atr], "atr": atr, "pc": pc, "raw": len(raw)}


# ---------------------------------------------------------------------------------------------------------------- random baseline
def random_levels(real: dict, cfg: dict, rng: np.random.Generator, thr) -> dict:
    """Random levels with the SAME count per rank as ``real`` (its merged, banded set), uniform in the same band around the last close, the
    same merge spacing between any two (``thr``). Highest rank first, so the scarce ranks get room."""
    atr, pc = real["atr"], real["pc"]
    lo, hi = pc - float(cfg["band_atr"]) * atr, pc + float(cfg["band_atr"]) * atr
    kept: list[Level] = []
    for rank in (YEAR, MONTH, WEEK, DAY):
        confs = [x.conf for x in real["levels"] if x.rank == rank]       # a random level takes the confluence of the real one it stands for
        want = len(confs)
        got, tries = 0, 0
        while got < want and tries < 200 * max(want, 1):
            tries += 1
            cand = Level(float(rng.uniform(lo, hi)), "R", rank, date.min, "random", confs[got])
            if all(abs(cand.price - k.price) > thr(cand, k) for k in kept):
                kept.append(cand)
                got += 1
    return {"levels": sorted(kept, key=lambda x: x.price), "atr": atr, "pc": pc, "raw": len(kept)}
