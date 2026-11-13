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

* T-3552 the forward event feed (``feed``: shared.contracts.forward_events, served by ideas GET
  /api/ideas/forward-events): expiries from the instrument master, the F&O ban list with NSE Clearing's MWPL levels
  (ban entry above 95%, exit at 80% or below), company results and board meetings, corporate actions (an action NSE
  adjusts contracts for, on an open leg's underlying inside its life, is an act-now line; so is a leg whose strike or lot
  in the instrument master no longer matches the leg), RBI and the official calendar. Each event keeps its source URL
  and read time; a source the feed could not read is said as UNKNOWN, never as "no event". ``horizon``: the longest
  open strategy's remaining life and the next listed expiry (forward_events.horizon_end).

Without a feed (``feed`` None) what is not read is listed in ``NOT_COVERED`` and served with every answer, so a missing
event is never read as "no event". With a feed only what no reader covers stays listed: index rebalances and the Union
Budget date until announced (docs/ARCHITECTURE.md section 9a, forward view).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Iterable

import shared.session
from shared.contracts import fo_settlement, forward_events as fe
from shared.contracts.kite_names import is_index

NOT_COVERED = ("company results and board meetings", "corporate actions (record dates, NSE contract adjustments)",
               "index rebalances", "the Union Budget date until the Government announces it")
NOT_COVERED_WORDS = "Not checked here: " + "; ".join(NOT_COVERED)
FEED_NOT_COVERED = (f"index rebalances ({fe.INDEX_REBALANCE_REASON})",
                    "the Union Budget date until the Government announces it")
BAN_NOT_READ = "F&O ban list: not read for this view"
URGENCY = {"ACT_NOW": "act-now", "BAN": "watch", "SETTLEMENT": "watch", "UNKNOWN": "watch", "ROLL": "watch"}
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
            facts: dict | None = None, schedule=None, feed: dict | None = None, horizon: date | None = None) -> dict:
    """{lines, items, act_now, horizon_end, not_covered, basis} for the open legs of one strategy on ``day``. A leg: a
    strategy leg (shared.contracts.strategy_legs.leg: instrument_type, option_right, strike, expiry, underlying, ...).
    ``feed``: the forward event feed (forward_events contract); ``horizon``: the calendar's end across every open
    strategy (forward_events.horizon_end); the legs' own last expiry when later."""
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
    own_end = expiries[-1] if expiries else None
    horizon = max([d for d in (own_end, horizon) if d is not None and d >= day], default=None)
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
    if feed is not None:
        items += _feed_items(day, legs, underlyings, expiries, horizon, feed)
    if stock_unds and (feed is None or ban is not None):
        if ban is None:
            items.append({"kind": "BAN", "date": None, "text": BAN_NOT_READ})
        else:
            for und in stock_unds:
                if und in ban:
                    items.append({"kind": "BAN", "date": day.isoformat(),
                                  "text": f"{und} is in today's F&O ban: only trades that reduce the position are allowed"})
    items.sort(key=lambda it: (it["kind"] != "ACT_NOW", it["date"] or "9999", it["kind"]))
    for it in items:
        it.setdefault("urgency", URGENCY.get(it["kind"], "info"))
    not_covered = NOT_COVERED_WORDS if feed is None else "Not checked here: " + "; ".join(FEED_NOT_COVERED)
    return {"lines": [it["text"][:1].upper() + it["text"][1:] for it in items], "items": items,
            "act_now": [it["text"] for it in items if it["kind"] == "ACT_NOW"],
            "horizon_end": horizon.isoformat() if horizon else None, "not_covered": not_covered,
            "sources": (feed or {}).get("sources"),
            "basis": shared.session.SESSIONS_TO_EXPIRY_BASIS, "label": "Information only, never a block"}


# Which feed sources concern a leg set: stock-only sources are not said for an index strategy.
_STOCK_SOURCES = ("fo_ban", "mwpl", "results", "corporate_actions")
_BAN_KINDS = ("BAN", "BAN_ENTRY", "BAN_EXIT", "BAN_STAYS")
_SAID = ("RESULTS", "BOARD_MEETING", "RBI_POLICY", "BUDGET", "OTHER")


def _feed_items(day: date, legs: list[dict], underlyings: list[str], expiries: list[date], horizon: date | None,
                feed: dict) -> list[dict]:
    """The feed's events and its unknown sources as forward items (T-3552)."""
    out: list[dict] = []
    stock = any(not is_index(u) for u in underlyings)
    unds = set(underlyings)
    for src in feed.get("sources") or []:
        if src.get("status") == fe.UNKNOWN and (stock or src.get("source") not in _STOCK_SOURCES):
            out.append({"kind": "UNKNOWN", "date": None, "source": src.get("source_url"),
                        "text": f"{src.get('label') or src.get('source')}: UNKNOWN ({src.get('reason') or 'not read'})"})
    events = [e for e in feed.get("events") or [] if isinstance(e, dict) and _day(e.get("effective_at"))]
    next_exp: dict[str, date] = {}
    for ev in events:
        when, sym = _day(ev["effective_at"]), ev.get("symbol")
        if ev.get("kind") == "EXPIRY" and sym in unds and when >= day:
            next_exp[sym] = min(next_exp.get(sym, when), when)
    for sym, when in sorted(next_exp.items()):
        if when not in expiries:
            out.append({"kind": "EXPIRY", "date": when.isoformat(), "source": "instrument master",
                        "text": f"next {sym} expiry {_dmy(when)} (instrument list)"})
    for ev in events:
        when, sym, kind = _day(ev["effective_at"]), ev.get("symbol"), ev.get("kind")
        if when < day or (horizon is not None and when > horizon) or (sym and sym not in unds):
            continue
        meta = {"source": ev.get("source_url"), "retrieved": ev.get("retrieved_at"), "event_id": ev.get("event_id")}
        moved = f" (moved from {_dmy(_day(ev['revisions'][-1]['effective_at']))})" if ev.get("revisions") else ""
        flag = "" if ev.get("verified", True) else " (UNVERIFIED: its page could not be opened)"
        if kind == "CORP_ACTION":
            out.append(_corporate_item(legs, ev, when, moved, meta))
        elif kind in _BAN_KINDS:
            out.append({"kind": "BAN", "date": when.isoformat(), "text": ev["title"], **meta})
        elif kind in _SAID:
            out.append({"kind": "EVENT", "date": when.isoformat(), "text": f"{ev['title']} on {_dmy(when)}{moved}{flag}",
                        **meta})
    out += _contract_changes(day, legs, feed)
    return out


def _corporate_item(legs: list[dict], ev: dict, when: date, moved: str, meta: dict) -> dict:
    """A corporate action on a held underlying: act-now when NSE adjusts contracts for it and a held option or future
    of that underlying is still open on its ex-date; otherwise an information line."""
    sym, details = ev["symbol"], ev.get("details") or {}
    held = [leg for leg in legs if str(leg.get("underlying") or "").upper() == sym
            and str(leg.get("instrument_type") or "").upper() in ("OPTION", "FUTURE")
            and (_day(leg.get("expiry")) or date.min) >= when]
    if details.get("adjusts") is True and held:
        names = ", ".join(str(leg.get("tradingsymbol") or f"{sym} {leg.get('strike') or ''} "
                              f"{leg.get('option_right') or leg.get('instrument_type')}").strip() for leg in held)
        return {"kind": "ACT_NOW", "date": when.isoformat(), **meta,
                "text": f"{sym}: {ev['title']}, ex-date {_dmy(when)}{moved}. NSE adjusts the strike and lot of open "
                        f"{sym} contracts after the close of the last cum day: your leg(s) {names} will change "
                        f"({details.get('why')})"}
    note = details.get("why") if details.get("adjusts") is not False else "no contract adjustment"
    return {"kind": "EVENT", "date": when.isoformat(), **meta,
            "text": f"{sym}: {ev['title']}, ex-date {_dmy(when)}{moved} ({note})"}


def _contract_changes(day: date, legs: list[dict], feed: dict) -> list[dict]:
    """A leg whose contract the instrument master lists with another strike or lot, or no longer lists, before its
    expiry: an act-now line (an adjusted or withdrawn contract). Said only when the master was read."""
    master = feed.get("contracts")
    known = any(s.get("source") == "instrument_master" and s.get("status") == fe.KNOWN for s in feed.get("sources") or [])
    if not isinstance(master, dict) or not known:
        return []
    out = []
    for leg in legs:
        ts = str(leg.get("tradingsymbol") or "").upper()
        expiry = _day(leg.get("expiry"))
        # the master read holds option contracts only (backtest.tools.catalogue: NFO-OPT), so a future is not compared
        if (not ts or ts not in master or str(leg.get("instrument_type") or "").upper() != "OPTION" or not expiry
                or expiry < day):
            continue
        row = master.get(ts)
        if row is None:
            out.append({"kind": "ACT_NOW", "date": day.isoformat(), "source": "instrument master",
                        "text": f"{ts}: no longer in today's instrument list before its expiry: check whether NSE "
                                "adjusted or replaced the contract"})
            continue
        changes = []
        for field, words in (("lot_size", "lot"), ("strike", "strike")):
            try:
                had, listed = float(leg.get(field)), float(row.get(field))
            except (TypeError, ValueError):
                continue
            if had != listed:
                changes.append(f"{words} {had:g} -> {listed:g}")
        if changes:
            out.append({"kind": "ACT_NOW", "date": day.isoformat(), "source": "instrument master",
                        "text": f"{ts}: the instrument list now shows {', '.join(changes)} (a corporate-action "
                                "adjustment): your leg's figures are out of date"})
    return out
