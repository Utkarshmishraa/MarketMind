"""T-3762: what is known about an index's session by the day-type call time, and the three classes the call reads.

Pure functions on one index's bars (1-minute or 5-minute, ``ts`` the bar's open, aware), shared.session only. They live in
shared.contracts because two owners need the same arithmetic: the nightly research (``backtest.research.day_state``, which
labels the day types and counts what followed each class) and the ideas service (today's call at call time from the bars it
holds; ``ideas.day_call``), neither importing the other's package (T-3377). RESEARCH / UNCALIBRATED: every threshold is a
convention, labelled wherever the figures are shown; nothing here gates, alerts or approves anything.
"""
from __future__ import annotations

from datetime import date, timedelta

from shared import session as session_clock

CALL_AFTER_OPEN_MINUTES = 60    # the call time: one hour after the open (10:15 on a normal day)
OPENING_RANGE_MINUTES = 15
GAP_FLAT_PCT = 0.30             # UNCALIBRATED: a gap smaller than this is "flat"
DRIVE_STRONG = 0.50             # UNCALIBRATED: the first hour moved at least half a typical day range


def pct(a: float, b: float) -> float:
    return (a - b) / b * 100.0


def session_record(bars: list, day: date, prev_close: float | None = None, schedule=None) -> dict | None:
    """One session's summary and its call-time features from the index's bars (``ts`` aware, open/high/low/close).
    None when the day has no bars or no session open. ``features`` is None when no bar closed before the call minute."""
    rows = sorted((b for b in bars if b.ts.astimezone(session_clock.IST).date() == day), key=lambda b: b.ts)
    opened = session_clock.session_open_at(day, schedule=schedule, any_day=True)
    if not rows or opened is None:
        return None
    high, low = max(b.high for b in rows), min(b.low for b in rows)
    out = {"session": day.isoformat(), "open": rows[0].open, "close": rows[-1].close, "high": high, "low": low,
           "range_pct": pct(high, low) if low > 0 else None, "prev_close": prev_close, "features": None}
    cut = opened + timedelta(minutes=CALL_AFTER_OPEN_MINUTES)
    early = [b for b in rows if b.ts < cut]
    if early:
        o_end = opened + timedelta(minutes=OPENING_RANGE_MINUTES)
        o_rows = [b for b in early if b.ts < o_end] or early
        out["call_price"] = early[-1].close
        out["features"] = {
            "gap_pct": pct(rows[0].open, prev_close) if prev_close else None,
            "drive_pct": pct(early[-1].close, rows[0].open),
            "opening_range_pct": pct(max(b.high for b in o_rows), min(b.low for b in o_rows))}
    return out


def bucket(features: dict | None, typical_range_pct: float | None, typical_or_pct: float | None) -> tuple | None:
    """The three classes the call reads: gap, first-hour drive against the typical range, opening range against its typical size."""
    if not features or not typical_range_pct or not typical_or_pct or features.get("gap_pct") is None:
        return None
    gap = features["gap_pct"]
    g = "gap_up" if gap >= GAP_FLAT_PCT else "gap_down" if gap <= -GAP_FLAT_PCT else "flat_open"
    ratio = features["drive_pct"] / typical_range_pct
    d = "drive_up" if ratio >= DRIVE_STRONG else "drive_down" if ratio <= -DRIVE_STRONG else "drive_weak"
    o = "wide_open_range" if features["opening_range_pct"] >= typical_or_pct else "narrow_open_range"
    return (g, d, o)
