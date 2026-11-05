"""T-495: India VIX context on each idea card (05 C7, R-100: annotate, never block). Pure: no I/O, no clock.

Input: the idea engine's stored INDIA VIX daily bars (IdeasService.refresh_daily keeps them with NIFTY; Kite instrument
token 264969, NSE INDICES). Output: the last close, its session, the 1-day change and the percentile of that close within
the last PERCENTILE_SESSIONS closes (share of closes at or below it). It is the PREVIOUS completed session's close (the
store holds completed sessions), labelled so; nothing here is a live VIX, a forecast or a gate. Too little or stale
history is UNAVAILABLE with the reason, never a number.
"""
from __future__ import annotations

from datetime import datetime

DAILY_KEY = "INDIA_VIX"
KITE_TOKEN = 264969          # INDIA VIX on NSE INDICES (Kite instrument list; tests/test_vix_history_t344.py fixture)
PERCENTILE_SESSIONS = 252    # about one year of sessions
MIN_SESSIONS = 60            # fewer closes than this: a percentile would mislead
MAX_AGE_DAYS = 5             # the last stored close older than this (calendar days): stale
LABEL = "context only: not used by any check or gate"


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") else None


def vix_context(bars: list, now: datetime) -> dict:
    """{state OK|UNAVAILABLE, close, session, change_pct, percentile_1y, n, basis, label, reason}."""
    closes = [(b.session, _num(b.close)) for b in bars or [] if _num(getattr(b, "close", None)) is not None]
    out = {"state": "UNAVAILABLE", "close": None, "session": None, "change_pct": None, "percentile_1y": None, "n": 0,
           "basis": "previous completed session's close (stored Kite daily bars)", "label": LABEL, "reason": None}
    if not closes:
        out["reason"] = "no India VIX history stored yet (filled by the daily scan)"
        return out
    session, close = closes[-1]
    out.update(close=round(close, 2), session=session.isoformat())
    age = (now.date() - session).days
    if age > MAX_AGE_DAYS:
        out["reason"] = f"India VIX history stale: last close {session.isoformat()} ({age} days old)"
        return out
    if len(closes) >= 2 and closes[-2][1]:
        out["change_pct"] = round((close / closes[-2][1] - 1) * 100, 2)
    window = [c for _, c in closes[-PERCENTILE_SESSIONS:]]
    out["n"] = len(window)
    if len(window) < MIN_SESSIONS:
        out["reason"] = f"only {len(window)} sessions of India VIX history (need {MIN_SESSIONS} for a percentile)"
        return out
    from shared.observability.percentile import percent_rank   # T-2642: the one percent rank
    out["percentile_1y"] = round(percent_rank(window, close), 1)
    out["state"] = "OK"
    return out
