"""T-3763: what is a normal volume and range for this instrument at this time of the day, and is the latest bar unusual.
RESEARCH / UNCALIBRATED, never a gate. Pure functions on 5-minute bars. It lives in shared.contracts because two owners read
it: the nightly job ``time_profile`` (backtest.tools.research_night) builds the table from stored bars, and the ideas service
judges the live bar against the stored table (ideas.unusual_bars), neither importing the other's package (T-3377).

The profile is per instrument and 5-minute bucket (minutes after the session's open, the open from ``shared.session``): over
the last 20 and the last 60 sessions BEFORE the day asked about, the 50th, 95th and 98th percentile of the bucket's volume and
of its range as a percent of the bar's low. A bucket with fewer than ``MIN_SESSIONS`` sessions says NOT ENOUGH DATA and flags
nothing. Indices have no volume: their volume columns stay None and only the range is judged. A bar is UNUSUAL above the
95th percentile for positions and watch names and the 98th for the market (the ticket's levels, UNCALIBRATED).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime

from shared import session as session_clock

LABEL = ("RESEARCH / UNCALIBRATED: a bar is called unusual against the instrument's own last sessions at the same time of "
         "day; it says the bar was big for the hour, not that anything will follow")
BUCKET_MINUTES = 5
WINDOWS = (20, 60)
MIN_SESSIONS = 20
LEVELS = {"position": 95, "watch": 95, "market": 98}   # the ticket's percentile per audience
NOT_ENOUGH = "NOT ENOUGH DATA"
MOVE_MINUTES = 30            # the span of ``move_pct``: the range of the 30 minutes that start at the bucket (T-3755 grading)
MOVE_LEVELS = (50, 70)


def quantile(values: list[float], pct: float) -> float | None:
    """The ``pct`` percentile by linear interpolation between the closest ranks (the usual 'inclusive' definition)."""
    xs = sorted(v for v in values if v is not None)
    if not xs:
        return None
    pos = (len(xs) - 1) * pct / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def bucket_of(ts: datetime, schedule=None) -> int | None:
    """The 5-minute bucket of a bar's open time: minutes after the session's open // 5, None outside the session day."""
    day = ts.astimezone(session_clock.IST).date()
    opened = session_clock.session_open_at(day, schedule=schedule, any_day=True)
    if opened is None or ts < opened:
        return None
    return int((ts - opened).total_seconds() // 60) // BUCKET_MINUTES


def day_buckets(bars: list, schedule=None) -> dict[int, dict]:
    """{bucket: {"volume", "range_pct"}} of one session's 5-minute bars (an index's bars carry volume 0 / None: volume None)."""
    out: dict[int, dict] = {}
    for b in bars:
        k = bucket_of(b.ts, schedule)
        if k is None or not b.low or b.low <= 0:
            continue
        vol = getattr(b, "volume", None)
        out[k] = {"volume": float(vol) if vol else None, "range_pct": (b.high - b.low) / b.low * 100.0,
                  "high": float(b.high), "low": float(b.low)}
    return out


def move_pct(day: dict[int, dict], bucket: int) -> float | None:
    """The range, in percent of its low, of the ``MOVE_MINUTES`` that start at ``bucket``; None when one of its bars is missing."""
    rows = [day.get(k) for k in range(bucket, bucket + MOVE_MINUTES // BUCKET_MINUTES)]
    if any(r is None or r.get("low") is None for r in rows):
        return None
    low = min(r["low"] for r in rows)
    return (max(r["high"] for r in rows) - low) / low * 100.0


def profile(sessions: dict[str, dict[int, dict]], as_of: date, windows: tuple = WINDOWS) -> dict:
    """{window: {bucket: {"sessions", "volume": {p50, p95, p98} | None, "range_pct": {...}, "state"}}} from ``sessions``
    ({ISO session: day_buckets}) using only sessions before ``as_of``."""
    days = sorted(d for d in sessions if d < as_of.isoformat())
    out: dict = {}
    for w in windows:
        recent = days[-w:]
        per: dict[int, dict[str, list]] = defaultdict(lambda: {"volume": [], "range_pct": [], "move_pct": []})
        for d in recent:
            for k, v in sessions[d].items():
                if (move := move_pct(sessions[d], k)) is not None:
                    per[k]["move_pct"].append(move)
                if v.get("volume") is not None:
                    per[k]["volume"].append(v["volume"])
                if v.get("range_pct") is not None:
                    per[k]["range_pct"].append(v["range_pct"])
        table = {}
        for k, cols in sorted(per.items()):
            n = len(cols["range_pct"])
            entry = {"sessions": n, "state": "OK" if n >= MIN_SESSIONS else NOT_ENOUGH}
            for col in ("volume", "range_pct"):
                entry[col] = ({f"p{p}": round(quantile(cols[col], p), 4) for p in (50, 95, 98)}
                              if cols[col] and n >= MIN_SESSIONS and len(cols[col]) >= MIN_SESSIONS else None)
            entry["move_pct"] = ({f"p{p}": round(quantile(cols["move_pct"], p), 4) for p in MOVE_LEVELS}
                                 if len(cols["move_pct"]) >= MIN_SESSIONS else None)
            table[k] = entry
        out[w] = table
    return {"label": LABEL, "as_of": as_of.isoformat(), "windows": out}


def revive(stored: dict) -> dict:
    """One instrument's stored profile (``instrument_profile`` of the nightly job, JSON: window and bucket keys are text) as the
    ``profile`` shape ``unusual`` reads (integer keys)."""
    windows = {int(w): {int(k): v for k, v in table.items()} for w, table in (stored.get("windows") or {}).items()}
    return {"label": LABEL, "windows": windows}


def unusual(prof: dict, bucket: int, bar: dict, audience: str = "watch", window: int = 20) -> list[dict]:
    """The flags of one bar ({"volume", "range_pct"}) at ``bucket``: VOLUME_UNUSUAL / RANGE_UNUSUAL when it is above the
    audience's percentile of the window's table. A bucket short of data flags nothing and says so (one NOT ENOUGH DATA entry)."""
    level = LEVELS[audience]
    row = ((prof.get("windows") or {}).get(window) or {}).get(bucket)
    if row is None or row["state"] != "OK":
        return [{"flag": None, "state": NOT_ENOUGH, "sessions": 0 if row is None else row["sessions"]}]
    out = []
    for col, name in (("volume", "VOLUME_UNUSUAL"), ("range_pct", "RANGE_UNUSUAL")):
        edge = (row.get(col) or {}).get(f"p{level}") if level in (95, 98) else None
        value = bar.get(col)
        if edge is not None and value is not None and value > edge:
            out.append({"flag": name, "value": round(value, 4), "above": f"p{level}", "edge": edge,
                        "window": window, "sessions": row["sessions"]})
    return out
