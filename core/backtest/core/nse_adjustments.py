"""T-3429: each split / bonus day the continuous-futures reader detects (``continuous.corporate_actions``) checked against NSE's
own record, the committed ``config/fo_adjustment_days.json`` (built from NSE's daily F&O bhavcopy by
``backtest.tools.fo_adjustment_days``: the day NSE replaced the stock's option strike ladder, i.e. adjusted its contracts).

Verdicts: ``CONFIRMED`` (NSE adjusted the stock's F&O contracts that session), ``NOT_A_CORPORATE_ACTION`` (the stock was in
F&O that session and the session before, both in the record, and NSE adjusted nothing: the step is market noise, e.g. a
basis shift in a crash), ``UNKNOWN`` (no NSE record for that session: before the inbox, a stock out of F&O, an index).
A NOT_A_CORPORATE_ACTION day is not adjusted as a split; CONFIRMED and UNKNOWN days keep the detector's call.
"""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

CONFIRMED = "CONFIRMED"
NOT_A_CORPORATE_ACTION = "NOT_A_CORPORATE_ACTION"
UNKNOWN = "UNKNOWN"
RECORD = Path(__file__).resolve().parents[2] / "config" / "fo_adjustment_days.json"


@lru_cache(maxsize=4)
def load(path: str | None = None) -> dict:
    """The committed NSE record ({} when absent: every day then reads UNKNOWN)."""
    p = Path(path) if path else RECORD
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def verdict(symbol: str, day: date, record: dict) -> str:
    """CONFIRMED / NOT_A_CORPORATE_ACTION / UNKNOWN for one detected day of one stock. Pure."""
    iso = day.isoformat()
    if any(r.get("day") == iso for r in (record.get("days") or {}).get(symbol, [])):
        return CONFIRMED
    for first, last in (record.get("spans") or {}).get(symbol, []):
        if first < iso <= last:       # listed that session and the one before (a span's first day has no session before)
            return NOT_A_CORPORATE_ACTION
    return UNKNOWN


def check(symbol: str, days: list[date], record: dict | None = None) -> tuple[list[date], list[dict]]:
    """(the detected days to treat as corporate actions, one {day, verdict} per detected day)."""
    record = load() if record is None else record
    checks = [{"day": d.isoformat(), "verdict": verdict(symbol, d, record)} for d in days]
    kept = [d for d, c in zip(days, checks) if c["verdict"] != NOT_A_CORPORATE_ACTION]
    return kept, checks


def confirmed_days(symbol: str, record: dict | None = None) -> list[date]:
    """T-3411: every session NSE adjusted ``symbol``'s F&O contracts (the record's days), oldest first."""
    record = load() if record is None else record
    return sorted(date.fromisoformat(r["day"]) for r in (record.get("days") or {}).get(symbol, []) if r.get("day"))
