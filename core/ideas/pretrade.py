"""T-3757 (first part): the check before you trade, for an option contract the owner is about to open.

Pure: every input is read by ideas/pretrade_router.py from what the app already holds (the contract's row of the Kite
instrument list in memory, its Kite quote through the one quote reader ideas/ideas/liquidity.py and its judgement
build_quote, today's Room against the owner's own daily-loss limit, the stored F&O ban list, the event check) and
passed in, with a fixed clock in tests. Each line carries its as-of time and source; a value that cannot be read says
"not read: <why>", never a guess.

Information only. It never says to take or skip a trade, recommends nothing, approves nothing and blocks nothing
(D-006: the share of the Room is a label, never a gate). MarketMind has no order code.
"""
from __future__ import annotations

from datetime import date, datetime

from shared.contracts.numeric import finite_number as _num

NOTICE = "Facts only. MarketMind gives no advice here and places no order."
SOURCE_LIST = "Kite instrument list (in memory)"
SOURCE_QUOTE = "Kite quote through market-data"
SOURCE_ROOM = "your own daily-loss limit and today's trades (Room today; advisory, never a block)"
SOURCE_BAN = "NSE F&O ban list (stored daily)"
SOURCE_EVENTS = "event check: NSE results, RBI policy and Budget dates"
# NSE F&O ban period: only trades that reduce open positions are allowed (NSE circular SURV71090 section 5.3.1,
# https://nsearchives.nseindia.com/content/circulars/SURV71090.pdf, retrieved 29 Oct 2026; cited in ideas/ban_list.py)
BAN_WORDS = "in today's F&O ban period: the exchange allows only trades that reduce open positions"


def _line(key: str, label: str, text: str, *, as_of: str | None, source: str, values: dict | None = None) -> dict:
    return {"key": key, "label": label, "state": "READ", "text": text, "as_of": as_of, "source": source,
            "values": values or {}}


def _not_read(key: str, label: str, why: str, *, source: str, as_of: str | None = None) -> dict:
    return {"key": key, "label": label, "state": "NOT_READ", "text": f"not read: {why}", "as_of": as_of,
            "source": source, "values": {}}


def _rupees(value: float) -> str:
    return f"₹{value:,.2f}"


def _price(value: float) -> str:
    return f"₹{value:g}" if value == int(value) else f"₹{value:,.2f}"


def contract_label(row: dict) -> str:
    """'NIFTY 24 Nov 2026 25000 CE'."""
    when = date.fromisoformat(str(row["expiry"])[:10])
    return f"{row['underlying']} {when.day} {when.strftime('%b')} {when.year} {float(row['strike']):g} {row['option_type']}"


def _book(quote: dict | None) -> tuple[float | None, float | None]:
    if not isinstance(quote, dict):
        return None, None
    bid, ask = _num(quote.get("bid")), _num(quote.get("ask"))
    return bid, ask


def _quote_age_words(quote: dict, now: datetime, max_age_s: float | None) -> str:
    """'' for a quote within the live limit; otherwise how old it is, so a closed-market quote is never read as live."""
    stamp = quote.get("as_of")
    try:
        at = datetime.fromisoformat(str(stamp)) if stamp else None
    except ValueError:
        at = None
    if at is None or at.tzinfo is None or max_age_s is None:
        return ""
    age = (now - at).total_seconds()
    return "" if age <= max_age_s else " (last quote, not live)"


def spread_lines(row: dict, quote: dict | None, quote_reason: str | None, lots: int, now: datetime,
                 max_age_s: float | None) -> list[dict]:
    """Lines 1 and 2: the spread in ticks and as a share of the price, and the cost of crossing it in and out."""
    label_s, label_c = "Spread", "Cost of the spread, in and out"
    bid, ask = _book(quote)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        why = quote_reason or "no two-sided bid and ask in the quote"
        return [_not_read("spread", label_s, why, source=SOURCE_QUOTE, as_of=(quote or {}).get("as_of")),
                _not_read("round_trip", label_c, why, source=SOURCE_QUOTE, as_of=(quote or {}).get("as_of"))]
    as_of, late = quote.get("as_of"), _quote_age_words(quote, now, max_age_s)
    spread = round(ask - bid, 4)
    pct = spread / ((ask + bid) / 2) * 100
    tick = _num(row.get("tick_size"))
    if tick and tick > 0:
        ticks = round(spread / tick)
        text = (f"{ticks} tick{'s' if ticks != 1 else ''} of {_price(tick)} ({_price(spread)}), {pct:.2f}% of the price; "
                f"bid {_price(bid)}, ask {_price(ask)}{late}")
    else:
        ticks = None
        text = (f"{_price(spread)}, {pct:.2f}% of the price; bid {_price(bid)}, ask {_price(ask)}{late}; ticks not read: "
                "the instrument list gives no tick size for this contract")
    lot = int(_num(row.get("lot_size")) or 0)
    lines = [_line("spread", label_s, text, as_of=as_of, source=f"{SOURCE_QUOTE}; tick size: {SOURCE_LIST}",
                   values={"bid": bid, "ask": ask, "spread": spread, "spread_ticks": ticks, "spread_pct": round(pct, 2),
                           "tick_size": tick})]
    if lot <= 0:
        lines.append(_not_read("round_trip", label_c, "the lot size is not in the instrument list", source=SOURCE_LIST))
        return lines
    qty = lots * lot
    cost = spread * qty
    lines.append(_line("round_trip", label_c,
                       f"{_rupees(cost)} for {lots} lot{'s' if lots != 1 else ''} ({qty:,} units) at this spread{late}; "
                       "brokerage, taxes and exchange fees are not counted here",
                       as_of=as_of, source=SOURCE_QUOTE, values={"rupees": round(cost, 2), "quantity": qty}))
    return lines


def risk_line(row: dict, quote: dict | None, stop: float | None, lots: int, room: dict | None,
              room_as_of: str | None) -> dict:
    """Line 3: the share of today's Room the stop distance would use (advisory, D-006: a label, never a gate)."""
    label = "Share of today's room"
    if stop is None:
        return _not_read("risk_share", label, "no stop price was given", source=SOURCE_ROOM)
    bid, ask = _book(quote)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return _not_read("risk_share", label, "no two-sided quote to measure the stop distance from",
                         source=SOURCE_QUOTE, as_of=(quote or {}).get("as_of"))
    lot = int(_num(row.get("lot_size")) or 0)
    if lot <= 0:
        return _not_read("risk_share", label, "the lot size is not in the instrument list", source=SOURCE_LIST)
    mid = (bid + ask) / 2
    distance = abs(mid - stop)
    if distance <= 0:
        return _not_read("risk_share", label, "the stop equals the middle of the quote, so there is no distance",
                         source=SOURCE_QUOTE, as_of=quote.get("as_of"))
    qty = lots * lot
    risk = distance * qty
    spread_share = (ask - bid) / distance * 100
    head = (f"a stop at {_price(stop)} is {_price(round(distance, 2))} from the middle of the quote: {_rupees(risk)} "
            f"for {lots} lot{'s' if lots != 1 else ''}; the spread is {spread_share:.0f}% of that distance")
    values = {"stop_distance": round(distance, 2), "risk_rupees": round(risk, 2),
              "spread_share_of_stop_pct": round(spread_share, 1)}
    room = room or {}
    left = _num(room.get("left"))
    if left is None:
        why = room.get("reason") or ("no daily-loss limit is set (System)" if room.get("state") == "NO_LIMIT"
                                     else "today's Room could not be read")
        return _line("risk_share", label, f"{head}; share of today's room not read: {why}", as_of=quote.get("as_of"),
                     source=f"{SOURCE_QUOTE}; {SOURCE_ROOM}", values=values)
    if left <= 0:
        text = f"{head}; today's room is used up ({_rupees(left)} left)"
    else:
        share = risk / left * 100
        values["share_of_room_pct"] = round(share, 1)
        text = f"{head}; that is {share:.0f}% of the {_rupees(left)} room left today"
    values["room_left"] = left
    return _line("risk_share", label, f"{text} (advisory)", as_of=room_as_of or quote.get("as_of"),
                 source=f"{SOURCE_QUOTE}; {SOURCE_ROOM}", values=values)


_VERDICT_WORDS = {"OK": "Within the app's liquidity limits", "THIN": "Thin"}


def liquidity_line(judged: dict | None, quote_reason: str | None) -> dict:
    """Line 4: the app's liquidity read of the contract (ideas/ideas/liquidity.py build_quote; its limits are risk.yaml
    option_quality, still UNVALIDATED, said in the line)."""
    label = "Liquidity"
    if not isinstance(judged, dict) or judged.get("verdict") not in _VERDICT_WORDS:
        why = "; ".join((judged or {}).get("reasons") or []) or quote_reason or "no live quote"
        return _not_read("liquidity", label, why, source=SOURCE_QUOTE, as_of=(judged or {}).get("as_of"))
    facts = []
    if judged.get("volume_lots") is not None:
        facts.append(f"{judged['volume_lots']:,.0f} lots traded today")
    if judged.get("oi_lots") is not None:
        facts.append(f"{judged['oi_lots']:,.0f} lots open")
    if judged.get("minutes_since_last_trade") is not None:
        facts.append(f"last trade {judged['minutes_since_last_trade']:g} min before the quote")
    head = _VERDICT_WORDS[judged["verdict"]]
    if judged["verdict"] == "THIN" and judged.get("reasons"):
        head += ": " + "; ".join(judged["reasons"])
    text = head + (" · " + ", ".join(facts) if facts else "") + " (limits not yet checked against past fills)"
    return _line("liquidity", label, text, as_of=judged.get("as_of"), source=f"{SOURCE_QUOTE}; core/config/risk.yaml "
                 "option_quality", values={"verdict": judged["verdict"], "volume_lots": judged.get("volume_lots"),
                                           "oi_lots": judged.get("oi_lots")})


def expiry_line(row: dict, today: date, as_of: str) -> dict:
    """Line 5: days to expiry and what that means for time value, in words only (the daily decay is not measured here)."""
    label = "Time to expiry"
    try:
        expiry = date.fromisoformat(str(row.get("expiry"))[:10])
    except ValueError:
        return _not_read("expiry", label, "the instrument list gives no expiry date", source=SOURCE_LIST)
    days = (expiry - today).days
    when = f"{expiry.strftime('%a')} {expiry.day} {expiry.strftime('%b %Y')}"
    if days <= 0:
        text = f"expires today ({when}): whatever time value is left is gone at the close"
    else:
        text = (f"expires {when}, in {days} calendar day{'s' if days != 1 else ''}: an option's time value shrinks as "
                "expiry nears and is gone at expiry")
    text += "; how much it loses a day is not measured here"
    return _line("expiry", label, text, as_of=as_of, source=SOURCE_LIST, values={"days": days, "expiry": expiry.isoformat()})


def ban_line(underlying: str, ban: dict | None, ban_reason: str | None, today: date) -> dict:
    """Line 6a: whether the underlying is in today's F&O ban period (the stored NSE list)."""
    label = "F&O ban list"
    if not isinstance(ban, dict):
        return _not_read("ban", label, ban_reason or f"no F&O ban list is stored for {today.isoformat()}",
                         source=SOURCE_BAN)
    names = {str(n).upper() for n in ban.get("names") or []}
    as_of = ban.get("fetched_at") or ban.get("loaded_at")
    if underlying.upper() in names:
        return _line("ban", label, f"{underlying} is {BAN_WORDS}", as_of=as_of, source=SOURCE_BAN,
                     values={"banned": True})
    return _line("ban", label, f"{underlying} is not on today's list", as_of=as_of, source=SOURCE_BAN,
                 values={"banned": False})


def events_line(underlying: str, events: dict | None, today: date, as_of: str) -> dict:
    """Line 6b: an event today for the underlying, and the events before the contract's expiry (ideas event check)."""
    label = "Events"
    if not isinstance(events, dict) or events.get("state") not in ("EVENT_IN_WINDOW", "NO_EVENT_FOUND"):
        return _not_read("events", label, (events or {}).get("detail") or "the event check could not be read",
                         source=SOURCE_EVENTS)
    listed = [e for e in events.get("events") or [] if isinstance(e, dict)]
    on_today = [e["label"] for e in listed if str(e.get("date"))[:10] == today.isoformat()]
    later = [f"{e['label']} on {e['date']}" for e in listed if str(e.get("date"))[:10] > today.isoformat()]
    head = (f"today: {'; '.join(on_today)}" if on_today
            else f"no results, RBI policy or Budget day for {underlying} today")
    tail = f"; before expiry: {'; '.join(later)}" if later else "; none listed before expiry"
    missing = events.get("unavailable") or []
    if missing:
        tail += " (not read: " + "; ".join(missing) + ")"
    return _line("events", label, head + tail, as_of=as_of, source=SOURCE_EVENTS,
                 values={"today": on_today, "before_expiry": later})


def build_check(*, code: str, row: dict | None, quote: dict | None, quote_reason: str | None, judged: dict | None,
                lots: int, stop: float | None, room: dict | None, room_as_of: str | None, ban: dict | None,
                ban_reason: str | None, events: dict | None, now: datetime, max_age_s: float | None,
                not_found: str | None = None) -> dict:
    """The served check. ``row``: the contract's instrument-list row (None: ``not_found`` says why, and every line says
    it was not read). ``quote``: the quote block (bid, ask, as_of) or None with ``quote_reason``; ``judged``: the app's
    liquidity judgement of it (build_quote)."""
    today = now.date()
    now_iso = now.isoformat()
    base = {"contract": code, "as_of": now_iso, "notice": NOTICE, "information_only": True, "blocks": False}
    if row is None:
        why = not_found or "the contract is not in the instrument list"
        keys = (("spread", "Spread"), ("round_trip", "Cost of the spread, in and out"),
                ("risk_share", "Share of today's room"), ("liquidity", "Liquidity"), ("expiry", "Time to expiry"),
                ("ban", "F&O ban list"), ("events", "Events"))
        return {**base, "found": False, "label": code, "lines": [_not_read(k, lab, why, source=SOURCE_LIST) for k, lab in keys]}
    underlying = str(row.get("underlying") or "").upper()
    lot = int(_num(row.get("lot_size")) or 0)
    lines = [*spread_lines(row, quote, quote_reason, lots, now, max_age_s),
             risk_line(row, quote, stop, lots, room, room_as_of),
             liquidity_line(judged, quote_reason),
             expiry_line(row, today, now_iso),
             ban_line(underlying, ban, ban_reason, today),
             events_line(underlying, events, today, now_iso)]
    return {**base, "found": True, "label": contract_label(row), "tradingsymbol": row.get("symbol"),
            "exchange": row.get("exchange"), "underlying": underlying, "lot_size": lot or None, "lots": lots,
            "quantity": lots * lot if lot else None, "stop": stop, "lines": lines}
