"""The check against Kite (owner 8 Nov 2026, Trades rebuild; moved from the web's components/personal/model.js
kiteReconcile / kiteBreakdown so the trades service sends it worked out): Kite's own positions book beside your trade
record's legs, by contract, at the SAME live prices, before charges.

Rules kept from the browser version (T-796, T-805, T-825, T-2260, T-3043, T-3177, T-3178):
* only the same session is compared: a failed latest read, a kept book of an earlier session (``book_current`` False),
  a read from another IST day than the record's day, or the book before the open with no trades says "not compared"
  and why, never a false difference;
* Kite's open quantity is re-priced from its lagging positions price to the record's live price;
* the record's side is the tracker's figure for the session Kite's book is on (``day.kite_book``: booked + open lots);
* a remainder not assignable to a returned contract is its own explicit row, never an inferred trade.
Read-only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

from typing import Any

from shared.contracts import kite_session
from shared.contracts.session_date import IST
from trades.personal_rules import _parse
from shared.contracts.numeric import parse_number


def _sign(side: Any) -> int:
    return -1 if str(side or "").upper() == "SELL" else 1


def _ist_day(value: Any) -> str | None:
    at = _parse(value)
    return at.astimezone(IST).date().isoformat() if at else None


def _open_pnl(item: dict) -> float | None:
    ltp, avg, qty = parse_number(item.get("ltp")), parse_number(item.get("avg_price")), parse_number(item.get("quantity"))
    if ltp is None or avg is None or qty is None:
        return None
    return (ltp - avg) * abs(qty) * _sign(item.get("side"))


def _not_compared(reason: str) -> dict:
    return {"state": "not_compared", "word": "not compared", "reason": reason, "kite_total": None, "mm_total": None,
            "difference": None, "rows": []}


def _unreadable(reason: str) -> dict:
    return {"state": "unreadable", "word": "could not be read", "reason": reason, "kite_total": None, "mm_total": None,
            "difference": None, "rows": []}


def _kite_rows(net: list, live: dict[str, float]) -> tuple[dict[str, dict], float]:
    out, total = {}, 0.0
    for r in net:
        sym = str(r["tradingsymbol"]).upper()
        qty, pnl, kpx = parse_number(r.get("quantity")), parse_number(r.get("pnl")), parse_number(r.get("last_price"))
        px = live.get(sym)
        at_live = pnl + qty * (px - kpx) if pnl is not None and qty and px is not None and kpx is not None else pnl
        total += at_live or 0.0
        avg = parse_number(r.get("average_price"))
        out[sym] = {"pnl": at_live, "qty": qty, "avg": avg if avg and avg > 0 else None,
                    "repriced": at_live != pnl, "sold": parse_number(r.get("sell_quantity"))}
    return out, total


def _record_legs(items: list, day: str | None) -> dict[str, list[dict]]:
    legs: dict[str, list[dict]] = {}
    for p in items:
        if not p.get("tradingsymbol"):
            continue
        is_open = str(p.get("status")).upper() == "OPEN"
        if not is_open and day and p.get("closed_at") and _ist_day(p["closed_at"]) != day:
            continue
        realised = parse_number(p.get("booked_today")) if is_open else parse_number(p.get("realised"))
        if realised is None:
            realised = 0.0 if is_open else parse_number(p.get("gross_pnl"))
        unrealised = _open_pnl(p) if is_open else 0.0
        pnl = None if realised is None or unrealised is None else realised + unrealised
        legs.setdefault(str(p["tradingsymbol"]).upper(), []).append({
            "name": p.get("name") or p.get("display_name") or p["tradingsymbol"], "state": "open" if is_open else "closed",
            "qty": parse_number(p.get("quantity")) or parse_number(p.get("max_quantity")),
            "avg": parse_number(p.get("avg_price")) if parse_number(p.get("avg_price")) is not None else parse_number(p.get("entry_price")),
            "pnl": None if pnl is None else round(pnl, 2)})
    return legs


def check(kite_read: dict | None, positions: dict | None, account: str | None = None) -> dict:
    """The check against Kite of the last Kite read (``tracker.kite_read``) and the positions body (status all).
    T-4039: ``account`` = ONE Kite account's own check: its rows of Kite's book against its own legs and its own book
    figure (``day.kite_book_by_account``), named in ``covers``; an account the last pass did not read is "not
    compared", never a match. None (a one-account machine): every row read, as before."""
    if not kite_read or not isinstance((kite_read.get("body") or {}).get("net"), list):
        reason = (kite_read or {}).get("error") or "Kite positions not read yet"
        return _unreadable(f"Kite positions could not be read ({reason}).")
    body, read_at, positions = kite_read["body"], kite_read.get("at"), positions or {}
    if kite_read.get("error"):
        when = _parse(read_at)
        return _not_compared(f"The latest Kite read failed ({kite_read['error']})"
                             + (f"; last good read {when.astimezone(IST):%H:%M}." if when else "."))
    if body.get("book_current") is False:
        return _not_compared(f"Kite's book is still the {body.get('book_session') or 'earlier'} session's; "
                             "compared again at the next read.")
    day = positions.get("day") or {}
    rec_day = day.get("date")
    if read_at and rec_day and _ist_day(read_at) != rec_day:
        return _not_compared(f"Kite's last read is from {_ist_day(read_at)}, your record's day is {rec_day}.")
    net = [r for r in body["net"] if isinstance(r, dict) and isinstance(r.get("tradingsymbol"), str)]
    view = day.get("view") or {}
    book = day.get("kite_book") or {}
    items = [i for i in positions.get("items") or [] if isinstance(i, dict)]
    if account is not None:
        read = body.get("accounts_read")
        if isinstance(read, list) and account not in read:
            return {**_not_compared("This account's Kite positions were not read in the last pass."),
                    "covers": [kite_session.account_meta(account)]}
        net = [r for r in net if (r.get("account_id") or kite_session.PRIMARY_ACCOUNT) == account]
        items = [i for i in items if kite_session.item_account(i) == account]
        by = day.get("kite_book_by_account")
        book = (by.get(account) or {}) if isinstance(by, dict) else book
    before_open = view.get("is_today") is False and book.get("session") != view.get("session")
    if before_open and net and all(not parse_number(r.get("quantity")) for r in net) \
            and not parse_number(day.get("trades")) and not parse_number(day.get("open_legs")):
        return _not_compared("Before the open Kite still lists the last session's closed positions; "
                             "the check starts with today's first trade.")
    open_items = [i for i in items if str(i.get("status")).upper() == "OPEN" and i.get("tradingsymbol")]
    live = {str(i["tradingsymbol"]).upper(): parse_number(i["ltp"]) for i in open_items if parse_number(i.get("ltp")) is not None}
    opens = [_open_pnl(i) for i in open_items]
    kite, kite_total = _kite_rows(net, live)
    booked = parse_number(book.get("booked"))
    mm_total = (booked + sum(opens) if booked is not None and None not in opens
                else parse_number(book.get("gross")))
    if mm_total is None:
        return _unreadable("Your record's day total is not worked out yet.")
    diff = mm_total - kite_total
    ok = abs(diff) <= 1 + len(net) * 0.5   # rupee rounding only: both sides use the same prices
    legs = _record_legs(items, _ist_day(positions.get("as_of")))
    rows = []
    for sym in sorted(set(kite) | set(legs)):
        k, ls = kite.get(sym), legs.get(sym, [])
        mm = round(sum(leg["pnl"] for leg in ls if leg["pnl"] is not None), 2)
        kp = (k or {}).get("pnl") or 0.0
        rows.append({"symbol": sym, "name": ls[0]["name"] if ls else sym, "kite_pnl": None if k is None else k["pnl"],
                     "kite_qty": None if k is None else k["qty"], "kite_avg": None if k is None else k["avg"],
                     "mm_pnl": mm, "difference": round(mm - kp, 2), "legs": ls,
                     "word": "not in Kite" if k is None else "not in record" if not ls
                     else "match" if abs(mm - kp) <= 1 else "differs"})
    gap_k = kite_total - sum((r["kite_pnl"] or 0.0) for r in rows)
    gap_m = mm_total - sum(r["mm_pnl"] for r in rows)
    if abs(gap_k) > 0.005 or abs(gap_m) > 0.005:
        rows.append({"symbol": "", "name": "Not assigned to a contract", "kite_pnl": round(gap_k, 2), "kite_qty": None,
                     "kite_avg": None, "mm_pnl": round(gap_m, 2), "difference": round(gap_m - gap_k, 2), "legs": [],
                     "word": "remainder"})
    return {"state": "match" if ok else "differences", "word": "match" if ok else "differences",
            "reason": ("Kite and your record agree at the same live prices, before charges." if ok else
                       "Kite and your record differ by more than rounding: fills or quantities differ."),
            "kite_total": round(kite_total, 2), "mm_total": round(mm_total, 2), "difference": round(diff, 2),
            "read_at": read_at, "rows": rows, "sources": SOURCES,
            "covers": covers(body) if account is None else [kite_session.account_meta(account)]}


def covers(body: dict) -> list[dict]:
    """T-3848 (live 17 Nov 2026: one "match" shown alike under A, B and Both): the accounts this ONE check adds
    together (the Kite read's ``accounts_read``; one account when the read names none), each as a screen names it
    (id, letter, label, role; never a key or token). The page says it is one check of these accounts together."""
    read = body.get("accounts_read")
    ids = [a for a in read if isinstance(a, str)] if isinstance(read, list) and read else [kite_session.PRIMARY_ACCOUNT]
    return [kite_session.account_meta(a) for a in ids]


# owner 10 Nov 2026: where each side comes from, said behind the check's ? (the two sides are never one source)
SOURCES = ("Kite: Kite's own positions book (its P&L, quantity and average), read from Kite through the broker service's "
           "read-only positions call, its open quantity re-priced to the live price. Your record: the trade legs "
           "MarketMind built from your Kite fills (booked lots plus open lots at the live price).")
