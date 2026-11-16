"""Time-of-day volatility profile of ONE instrument (owner 16 Nov 2026, workstream B3). MODEL research output only.

Intraday volatility is U-shaped (high after the open and before the close; Wood, McInish and Ord 1985, J. Finance
40(3):723-739; Andersen and Bollerslev 1997, J. Empirical Finance 4(2-3):115-158), so "this candle is 3x normal" must
be against the SAME time bucket of the same instrument, not the full-day average.

``profile`` buckets each bar on the session grid (``shared.contracts.engine_bars.bucket_open``, anchor SESSION_GRID:
the one session owner places the buckets, special sessions included) and keeps, per bucket: the observations (one
per session), the median and quantiles of the candle range ln(high / low), the mean squared log return (from the
previous bucket's close; the day's first bucket from its open, so the overnight gap is left out) and that bucket's
share of the day's variance. A bucket with fewer than ``min_obs`` sessions says NOT ENOUGH DATA.
``normalise`` places one candle against its bucket: the ratio to the bucket median and its percentile there.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Sequence

import numpy as np

LABEL = "MODEL"


def parse_ts(value) -> datetime | None:
    """A bar time from a datetime or an ISO string (None when unreadable)."""
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace(" ", "T"))
    except ValueError:
        return None


def bucket_key(at: datetime, minutes: int, schedule=None) -> str | None:
    """'HH:MM' (IST) of the bucket holding ``at`` on the session grid; None when the day has no grid. Pass one loaded
    ``schedule`` (shared.session.load()) when bucketing many bars."""
    import shared.session
    from shared.contracts.engine_bars import SESSION_GRID, bucket_open
    if at.tzinfo is None:
        at = at.replace(tzinfo=shared.session.IST)
    start = bucket_open(at, int(minutes), SESSION_GRID, schedule)
    return None if start is None else start.astimezone(shared.session.IST).strftime("%H:%M")


def confidence(n: int, min_obs: int) -> str:
    """NOT ENOUGH DATA below ``min_obs`` sessions, LOW below 2x, MEDIUM below 4x, else HIGH."""
    if n < min_obs:
        return "NOT ENOUGH DATA"
    if n < 2 * min_obs:
        return "LOW"
    if n < 4 * min_obs:
        return "MEDIUM"
    return "HIGH"


def profile(bars: Sequence[dict], *, minutes: int, min_obs: int = 30, instrument: str | None = None) -> dict:
    """``bars``: one instrument's bars (``ts`` IST, open/high/low/close) at the ``minutes`` interval or finer; finer
    bars are combined into their bucket (high = max, low = min, close = last). ``min_obs`` (input, UNCALIBRATED)."""
    import shared.session
    schedule = shared.session.load()             # loaded once (COMMANDS.md known problem 22)
    cells: dict = defaultdict(dict)              # (day, key) -> {open, high, low, close}
    for b in sorted(bars, key=lambda r: str(r.get("ts"))):
        at = parse_ts(b.get("ts"))
        try:
            h, lo, c = float(b["high"]), float(b["low"]), float(b["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if at is None or not (h > 0 and lo > 0 and c > 0):
            continue
        key = bucket_key(at, minutes, schedule)
        if key is None:
            continue
        cell = cells[(at.date().isoformat(), key)]
        o = b.get("open")
        cell.setdefault("open", float(o) if o and float(o) > 0 else c)
        cell["high"] = max(cell.get("high", h), h)
        cell["low"] = min(cell.get("low", lo), lo)
        cell["close"] = c
    by_day: dict = defaultdict(list)
    for (day, key), cell in cells.items():
        by_day[day].append((key, cell))
    ranges: dict = defaultdict(list)
    sq: dict = defaultdict(list)
    for day in sorted(by_day):
        prev = None
        for key, cell in sorted(by_day[day]):
            ranges[key].append(math.log(cell["high"] / cell["low"]))
            sq[key].append(math.log(cell["close"] / (prev if prev is not None else cell["open"])) ** 2)
            prev = cell["close"]
    mean_sq = {k: float(np.mean(v)) for k, v in sq.items() if v}
    total = sum(mean_sq.values())
    out = {}
    for key in sorted(ranges):
        r = np.asarray(ranges[key])
        n = len(r)
        row = {"sessions": n, "confidence": confidence(n, min_obs)}
        if n >= min_obs:
            row.update({"median_range": float(np.median(r)), "q25_range": float(np.quantile(r, 0.25)),
                        "q75_range": float(np.quantile(r, 0.75)), "q95_range": float(np.quantile(r, 0.95)),
                        "median_range_se": float(1.2533 * r.std(ddof=1) / math.sqrt(n)),
                        "mean_sq_return": mean_sq.get(key), "variance_share": (mean_sq[key] / total) if key in mean_sq and total else None})
        out[key] = row
    return {"label": LABEL, "instrument": instrument, "minutes": int(minutes), "min_obs": int(min_obs),
            "sessions": len(by_day), "buckets": out, "_ranges": {k: sorted(v) for k, v in ranges.items()}}


def normalise(prof: dict, at, high: float, low: float) -> dict:
    """One candle against its own bucket: ratio to the bucket's median range and the percentile of its range among
    that bucket's sessions. NOT ENOUGH DATA when the bucket is thin or unknown."""
    when = parse_ts(at)
    key = bucket_key(when, prof["minutes"]) if when else None
    row = prof["buckets"].get(key) if key else None
    base = {"label": LABEL, "instrument": prof.get("instrument"), "bucket": key}
    if not row or "median_range" not in row or not (high > 0 and low > 0):
        return {**base, "state": "NOT ENOUGH DATA", "sessions": (row or {}).get("sessions", 0)}
    rng = math.log(high / low)
    hist = prof["_ranges"][key]
    pct = 100.0 * float(np.searchsorted(hist, rng, side="right")) / len(hist)
    return {**base, "state": "OK", "range": rng, "ratio_to_bucket_median": rng / row["median_range"] if row["median_range"] else None,
            "percentile_in_bucket": round(pct, 1), "sessions": row["sessions"], "confidence": row["confidence"]}


def hold_variance_share(prof: dict, keys: Sequence[str]) -> dict:
    """The share of an average day's intraday variance that falls in the buckets ``keys`` (a hold window)."""
    rows = [prof["buckets"].get(k) or {} for k in keys]
    shares = [r.get("variance_share") for r in rows]
    if not keys or any(s is None for s in shares):
        return {"state": "NOT ENOUGH DATA", "buckets": list(keys)}
    return {"state": "OK", "share": float(sum(shares)), "buckets": list(keys),
            "min_sessions": min(int(r.get("sessions", 0)) for r in rows)}
