"""T-3217 (owner 7 Nov 2026: "not seeing any prediction based on GIFT Nifty on trades page"): the GIFT NIFTY read of the
next NIFTY open (or today's, before the open) for the book and for each open leg: which way the open is likely to go,
whether that is with or against the leg, and how often that read was right on the sessions the GIFT gap study held back.

ONE estimate: market-data's (GET /api/market/gift-nifty, read by trades.at_open.EstimateReader and passed in here); its
``gap_side`` and ``held_back`` record come from market-data too (market_data.gift_nifty.with_held_back). Nothing is
re-estimated here: this module only says what the read means for a leg (segment-generic: option bought or sold, CE or
PE, future, shares) and checks the read is still for an open that has not happened (shared.session).
Fail closed: a read that is missing, stale, or for an open that has passed says so in words and gives no direction.
A planning read, never advice: it sizes, approves or places nothing.
"""
from __future__ import annotations

from datetime import date, datetime

import shared.session
from shared.contracts.session_date import IST

LABEL = "PLANNING READ"
NOTE = "A planning read from GIFT NIFTY, not advice: by the pre-open, option prices already carry the expected gap."
READ, NOT_AVAILABLE = "READ", "NOT_AVAILABLE"
SLOT_WORDS = {"night": "night read (21:30)", "morning": "morning read", "preopen": "pre-open read"}
SIDE_WORDS = {"UP": "higher", "DOWN": "lower"}


def _num(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _long_date(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def record_words(record: dict | None) -> str | None:
    """'Right 91 of 98 times when the pre-open read pointed lower (215 of 249 pre-open reads), held-back sessions after
    31 Oct 2025.' None when market-data sent no record (no figure is made up)."""
    if not isinstance(record, dict) or not isinstance(record.get("all"), dict):
        return None
    slot = SLOT_WORDS.get(str(record.get("slot")), f"{record.get('slot')} read")
    every, side = record["all"], record.get("this_side")
    after = _day(record.get("held_back_after"))
    tail = f", held-back sessions after {_long_date(after)}" if after else ", held-back sessions"
    lean = SIDE_WORDS.get(str(record.get("side")))
    if lean and isinstance(side, dict):
        return (f"Right {side['right']} of {side['of']} times when the {slot} pointed {lean} "
                f"({every['right']} of {every['of']} {slot}s){tail}.")
    return f"Direction right {every['right']} of {every['of']} {slot}s{tail}."


def book_read(estimate: dict | None, now: datetime, schedule=None) -> dict:
    """The page's read: {state READ, target_session, side, gap_pct, as_of (GIFT quote time), live, slot, record,
    record_words, label, note} or {state NOT_AVAILABLE, target_session, reason, last_quote_at}."""
    est = estimate if isinstance(estimate, dict) else {}
    target = _day(est.get("target_session"))
    base = {"label": LABEL, "note": NOTE, "target_session": target.isoformat() if target else None}
    last = (est.get("last_quote") or {}).get("at") if isinstance(est.get("last_quote"), dict) else None

    def missing(reason: str) -> dict:
        return {**base, "state": NOT_AVAILABLE, "reason": reason, "last_quote_at": last or est.get("gift_at")}

    if est.get("status") != "OK":
        return missing(str(est.get("reason") or f"market-data has no GIFT NIFTY read ({est.get('status') or 'no answer'})"))
    gap, side = _num(est.get("implied_gap_pct")), est.get("gap_side")
    if gap is None or side not in ("UP", "DOWN", "FLAT") or target is None or not est.get("gift_at"):
        return missing("market-data's GIFT NIFTY read is incomplete (no gap, side, open or time)")
    opens = shared.session.session_open_at(target, "CM_CAS", schedule)
    if opens is None:
        return missing(f"the {_long_date(target)} open is not a verified session")
    if now.astimezone(IST) >= opens:
        return missing(f"this read was for the {_long_date(target)} open, which has already happened")
    record = est.get("held_back") if isinstance(est.get("held_back"), dict) else None
    return {**base, "state": READ, "side": side, "gap_pct": round(gap, 2), "as_of": est.get("gift_at"),
            "live": est.get("read_slot") == "live", "slot": (record or {}).get("slot"),
            "record": record, "record_words": record_words(record)}


def exposure(item: dict) -> tuple[int, str] | None:
    """(+1 gains when the underlying rises / -1 gains when it falls, what the leg is in words), or None (not known)."""
    qty = _num(item.get("quantity"))
    if not qty:
        return None
    sold = str(item.get("side") or "").upper() == "SELL" or qty < 0
    kind = str(item.get("kind") or "").upper()
    if kind == "OPTION":
        right = str(item.get("option_type") or "").upper()
        if right not in ("CE", "PE"):
            return None
        sign = (1 if right == "CE" else -1) * (-1 if sold else 1)
        return sign, f"{'sold' if sold else 'bought'} {right}"
    if kind == "FUTURE":
        return (-1 if sold else 1), f"{'short' if sold else 'long'} future"
    if kind == "EQUITY":
        return (-1 if sold else 1), f"{'sold' if sold else 'bought'} shares"
    return None


def leg_read(item: dict, book: dict, name: str = "NIFTY", beta: float = 1.0, beta_note: str | None = None) -> dict:
    """One open leg: {effect WITH / AGAINST / NO_LEAN, words} for a READ, else {effect NOT_AVAILABLE, words}. ``name``:
    the leg's underlying (trades.at_open.underlying_name); ``beta``: its gap beta to NIFTY (trades.at_open.leg_beta),
    whose sign decides which way that underlying is read to open."""
    if book.get("state") != READ:
        return {"effect": NOT_AVAILABLE, "words": f"No GIFT NIFTY read: {book.get('reason')}."}
    held = exposure(item)
    if held is None:
        return {"effect": NOT_AVAILABLE, "words": "No GIFT NIFTY read for this leg: its side or type is not known."}
    sign, what = held
    if book["side"] == "FLAT":
        return {"effect": "NO_LEAN", "words": f"NIFTY is read to open about flat: no lean for this {what}."}
    up = book["side"] == "UP"
    moves_up = up if beta >= 0 else not up
    under = name or "the underlying"
    follows = "" if under == "NIFTY" else f" (if {under} follows NIFTY: {beta_note or 'not measured'})"
    good = (sign > 0) == moves_up
    return {"effect": "WITH" if good else "AGAINST",
            "words": (f"{'With' if good else 'Against'} this {what}: NIFTY is read to open {SIDE_WORDS[book['side']]}, "
                      f"and this {what} {'gains' if good else 'loses'} when {under} opens "
                      f"{'higher' if moves_up else 'lower'}{follows}.")}


def attach(items: list[dict], estimate: dict | None, now: datetime, schedule=None) -> dict:
    """Each OPEN item gains ``gift_read`` (leg_read); the answer is the book's read (book_read)."""
    from trades import at_open   # the one gap-beta reader (config/gap_beta.yaml)
    book = book_read(estimate, now, schedule)
    for item in items:
        if item.get("status") != "OPEN":
            continue
        name = at_open.underlying_name(item)
        beta, _, assumed, beta_one = at_open.leg_beta(item)
        note = (None if name == "NIFTY" else "assumed to move like NIFTY, no beta measured" if beta_one
                else assumed or f"it moves about {beta:.2f} times NIFTY's gap, measured")
        item["gift_read"] = leg_read(item, book, name, beta, note)
    return book
