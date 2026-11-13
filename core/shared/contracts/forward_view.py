"""T-3549 Part 4 (owner 14 Nov 2026: "the system must look forward: multi-day holds, expiry and settlement windows,
rolls, events ahead"): what lies ahead of one open strategy or position, in plain words, from facts already held.

INFORMATION ONLY: nothing here gates, sizes, approves or places anything. Pure over its inputs:

* time: the one session calendar (shared.session: trading sessions to expiry with its counting basis, holidays and
  special sessions, the next session);
* settlement: config/derivatives_settlement.yaml through shared.contracts.fo_settlement (the stock-option
  delivery-margin window, its dated primary-source rows; an index option is cash settled);
* scheduled events: config/event_calendar.yaml through shared.contracts.option_facts.load_events (each row with its
  official URL and read date; an UNVERIFIED row says so);
* the F&O ban list: only when the caller passes the day's NSE list (``ban``: a set of underlyings); None = not read,
  said as such, never "not banned".

What this does NOT cover is listed in ``NOT_COVERED`` and served with every answer, so a missing event is never read as
"no event": company results and board meetings, corporate actions (record dates, NSE contract adjustments), index
rebalances and the Union Budget date are not read here (docs/ARCHITECTURE.md section 9a, forward view).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Iterable

import shared.session
from shared.contracts import fo_settlement
from shared.contracts.kite_names import is_index

NOT_COVERED = ("company results and board meetings", "corporate actions (record dates, NSE contract adjustments)",
               "index rebalances", "the Union Budget date until the Government announces it")
NOT_COVERED_WORDS = "Not checked here: " + "; ".join(NOT_COVERED)
BAN_NOT_READ = "F&O ban list: not read for this view"
HORIZON_CAP_DAYS = 120   # the calendar walk's bound (a monthly contract three series out); longer spans are cut


def _day(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _dmy(day: date) -> str:
    return day.strftime("%a %d %b")


def _sessions(n: int) -> str:
    return f"{n} session{'' if n == 1 else 's'}"


def window_entry_day(day: date, expiry: date, window: int, schedule=None) -> date | None:
    """The first session on or after ``day`` that is inside a ``window``-session delivery window of ``expiry`` (sessions
    to expiry <= window, the one counting rule); None when the window is not ahead."""
    cursor = day
    for _ in range(HORIZON_CAP_DAYS):
        if cursor > expiry:
            return None
        if shared.session.may_be_session(cursor, schedule=schedule) and \
                shared.session.trading_sessions_to_expiry(cursor, expiry, schedule) <= window:
            return cursor
        cursor += timedelta(days=1)
    return None


def closed_days_ahead(day: date, until: date, schedule=None) -> list[date]:
    """Weekdays after ``day`` up to ``until`` that are not sessions (exchange holidays) on the session calendar."""
    out, cursor = [], day + timedelta(days=1)
    end = min(until, day + timedelta(days=HORIZON_CAP_DAYS))
    while cursor <= end:
        if shared.session.is_holiday(cursor, schedule=schedule):
            out.append(cursor)
        cursor += timedelta(days=1)
    return out


def forward(day: date, legs: Iterable[dict], *, events: list[dict] | None = None, ban: set[str] | None = None,
            facts: dict | None = None, schedule=None) -> dict:
    """{lines, items, horizon_end, not_covered, basis} for the open legs of one strategy on ``day``. A leg: a strategy
    leg (shared.contracts.strategy_legs.leg: instrument_type, option_right, strike, expiry, underlying, ...)."""
    facts = facts if facts is not None else fo_settlement.load_facts()
    legs = [leg for leg in legs if isinstance(leg, dict)]
    items: list[dict] = []
    expiries = sorted({e for e in (_day(leg.get("expiry")) for leg in legs) if e is not None and e >= day})
    underlyings = sorted({str(leg.get("underlying") or "").upper() for leg in legs if leg.get("underlying")})
    for expiry in expiries:
        n = shared.session.trading_sessions_to_expiry(day, expiry, schedule)
        when = "expires today" if expiry == day else f"expires in {_sessions(n)} ({_dmy(expiry)})"
        items.append({"kind": "EXPIRY", "date": expiry.isoformat(), "sessions": n,
                      "text": f"{when}" if len(expiries) == 1 else f"Legs of {_dmy(expiry)}: {when}"})
    if len(expiries) > 1:
        items.append({"kind": "ROLL", "date": expiries[0].isoformat(),
                      "text": f"Legs expire on {len(expiries)} dates: the nearest leg ends {_dmy(expiries[0])}, "
                              f"the rest stay open (a roll or a close is your decision)"})
    row = fo_settlement.row_on(facts.get("physical_settlement"), day)
    window = int((row or {}).get("window_sessions") or 0) if (row or {}).get("stock_derivatives") == "PHYSICAL" else None
    for und in underlyings:
        if is_index(und):
            continue
        for expiry in sorted({_day(leg.get("expiry")) for leg in legs if str(leg.get("underlying") or "").upper() == und
                              and str(leg.get("instrument_type") or "").upper() in ("OPTION", "FUTURE")
                              and _day(leg.get("expiry")) and _day(leg.get("expiry")) >= day}):
            if window is None:
                items.append({"kind": "SETTLEMENT", "date": expiry.isoformat(), "text": f"{und}: no physical-settlement "
                              f"rule known on this day (settlement window UNKNOWN)"})
                continue
            entry = window_entry_day(day, expiry, window, schedule)
            if entry is None:
                continue
            text = (f"{und}: inside the {window}-session delivery-margin window now (physical settlement on "
                    f"{_dmy(expiry)})" if entry <= day else
                    f"{und}: enters the {window}-session delivery-margin window on {_dmy(entry)} (physical settlement "
                    f"on {_dmy(expiry)})")
            items.append({"kind": "SETTLEMENT", "date": entry.isoformat(), "text": text})
    horizon = expiries[-1] if expiries else None
    if horizon is not None:
        for closed in closed_days_ahead(day, horizon, schedule):
            items.append({"kind": "HOLIDAY", "date": closed.isoformat(), "text": f"Market closed {_dmy(closed)} (exchange holiday)"})
        for ev in events or []:
            when = _day(ev.get("date"))
            if when is None or not (day <= when <= horizon):
                continue
            symbols = [str(s).upper() for s in ev.get("symbols") or []]
            if symbols and not set(symbols) & set(underlyings):
                continue
            flag = "" if ev.get("verified", True) else " (UNVERIFIED: its page could not be opened)"
            items.append({"kind": "EVENT", "date": when.isoformat(), "text": f"{ev.get('label')} on {_dmy(when)}{flag}",
                          "source": ev.get("source"), "retrieved": ev.get("retrieved")})
    stock_unds = [u for u in underlyings if not is_index(u)]
    if stock_unds:
        if ban is None:
            items.append({"kind": "BAN", "date": None, "text": BAN_NOT_READ})
        else:
            for und in stock_unds:
                if und in ban:
                    items.append({"kind": "BAN", "date": day.isoformat(),
                                  "text": f"{und} is in today's F&O ban: only trades that reduce the position are allowed"})
    items.sort(key=lambda it: (it["date"] or "9999", it["kind"]))
    return {"lines": [it["text"][:1].upper() + it["text"][1:] for it in items], "items": items,
            "horizon_end": horizon.isoformat() if horizon else None, "not_covered": NOT_COVERED_WORDS,
            "basis": shared.session.SESSIONS_TO_EXPIRY_BASIS, "label": "Information only, never a block"}
