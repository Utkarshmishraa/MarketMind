"""T-1642: the one reader of Zerodha's MIS (intraday) auto square-off time for a day (config/broker_rules.yaml).

A regular session uses ``zerodha.mis_square_off_ist``. A special session (Muhurat Sun 8 Nov 2026) uses only its own
cited row under ``zerodha.special_sessions`` (keyed by ISO date, with evidence url/title/retrieved and all three
segment times); a special session without such a row has NO square-off time (None: fail closed, never the regular-day
value guessed onto it). Information only: MarketMind never squares off or places an order.
"""
from __future__ import annotations

from datetime import date, time

import market_schedule

SEGMENTS = ("fo", "cas_stocks", "non_cas_stocks")


def special_row(rules: dict, day: date) -> dict | None:
    """The cited special-session row for ``day`` or None when it is missing or incomplete (no evidence row with url,
    title and retrieved, or a segment time missing)."""
    row = ((rules or {}).get("special_sessions") or {}).get(day.isoformat())
    if not isinstance(row, dict):
        return None
    evidence = row.get("evidence") or []
    cited = any(isinstance(e, dict) and all(e.get(k) for k in ("url", "title", "retrieved")) for e in evidence)
    times = row.get("mis_square_off_ist") or {}
    if not cited or not row.get("verified_on") or not all(times.get(s) for s in SEGMENTS):
        return None
    return row


def mis_square_off(rules: dict, day: date, segment: str, schedule=None) -> time | None:
    """Zerodha's MIS square-off time (IST) for ``segment`` (fo, cas_stocks, non_cas_stocks) on ``day``; None when it
    is not known (special session without a cited row, unreadable value)."""
    if segment not in SEGMENTS:
        raise ValueError(f"unknown MIS segment {segment!r}")
    sched = schedule or market_schedule.load()
    if sched.special_session(day) is not None:
        row = special_row(rules, day)
        if row is None:
            return None
        value = row["mis_square_off_ist"][segment]
    else:
        value = ((rules or {}).get("mis_square_off_ist") or {}).get(segment)
    if not value:
        return None
    try:
        return market_schedule.resolve_time(str(value), day, sched)
    except ValueError:
        return None
