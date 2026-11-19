"""Stage 1: one Strategy idea from a live chain. Pure: every read is passed in, no clock but ``now``.

* strikes: the research template's own rules (config/multileg_research.yaml ``templates``) through the one chooser
  (shared.contracts.strike_rules.choose_legs) on the session's listed contracts; a DELTA rule reads the at-the-money
  call's implied volatility, solved from its live mid (strategy_math.solve_iv);
* prices: each leg at its marketable side of the live book: a bought leg at the ask, a sold leg at the bid (never the
  last trade or the mid). A leg with no live two-sided quote (missing, stale, one-sided) means NO idea, with the reason:
  a stale chain is never proposed (fails closed);
* numbers: strategy_math.payoff (EXACT at expiry): net debit / credit, max loss, max profit, breakevens;
* exits (owner 16 Nov 2026 night): the template's exits as the paper record applies them
  (shared.contracts.multileg_exits.paper_exits: a credit structure stops when buying it back costs
  ``credit_stop_multiple`` times the credit received, capped by its max loss), so the card states the rule the record
  follows;
* then ``attach``: the Kite basket margin (a CALCULATION, never the max loss), the advisory fits-budget word against the
  Room (D-006: a label, never a gate), the scheduled events before expiry and the research grade (NOT CERTIFIED).

Decision support only: nothing here places, sizes or approves an order.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from shared.contracts import multileg_exits as mx
from shared.contracts import strategy_math as sm
from shared.contracts.numeric import finite_number as _num
from shared.contracts.strike_rules import choose_legs, years_to_expiry
from shared.session import IST

YES, NO, UNKNOWN = "YES", "NO", "UNKNOWN"
NOT_TESTED, NOT_CERTIFIED = "NOT TESTED", "NOT CERTIFIED"
TAKEABLE = "TAKEABLE"   # backtest.multileg_certify.TAKEABLE: certified on its paper record and approved by the owner
ATM_CALL = {"legs": [{"side": "BUY", "type": "CE", "lots": 1, "strike": {"rule": "ATM", "n": 0}}]}


@dataclass(frozen=True)
class Book:
    """One contract's live book top: bid, ask and when it was quoted (aware)."""
    bid: float | None
    ask: float | None
    at: datetime | None


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at is not None else None


def wanted(template: dict, direction: int | None) -> bool:
    """A neutral template (direction any) always; a directional one only on the day's trend side (+1 bull, -1 bear)."""
    side = template.get("direction")
    return side == "any" or (side == "bull" and direction == 1) or (side == "bear" and direction == -1)


def _book_price(book: Book | None, side: str, now: datetime, stale_after: float | None, schedule) -> tuple[float | None, str | None]:
    if book is None:
        return None, "no live quote"
    bid, ask = _num(book.bid), _num(book.ask)
    if not bid or not ask or bid <= 0 or ask <= 0 or ask < bid:
        return None, "no two-sided quote"
    quality = sm.quote_quality(sm.Quote((bid + ask) / 2, book.at), now, stale_after_seconds=stale_after, schedule=schedule)
    if quality != "LIVE":
        return None, f"quote {quality.lower().replace('_', ' ')}"
    return (ask if side == "BUY" else bid), None


def atm_iv(underlying: str, contracts: list, books: dict, *, session: date, now: datetime, spot: float, rate: float,
           min_days: int, stale_after: float | None, schedule=None) -> tuple[float | None, str | None]:
    """The at-the-money call's implied volatility from its live mid on the expiry the templates use, or (None, why)."""
    picked, why = choose_legs(ATM_CALL, contracts, underlying, session, now, spot, None, rate, min_days)
    if picked is None:
        return None, why
    c = picked[0]
    book = books.get(c.tradingsymbol)
    _, bad = _book_price(book, "BUY", now, stale_after, schedule)
    if bad:
        return None, f"at-the-money call: {bad}"
    mid = (float(book.bid) + float(book.ask)) / 2
    solved = sm.solve_iv(mid, spot, float(c.strike), years_to_expiry(now, c.expiry, underlying), rate, 0.0, "CE")
    return solved["iv"], solved["reason"]


def propose(name: str, template: dict, *, underlying: str, spot: float, contracts: list, books: dict, now: datetime,
            rate: float, min_days: int, lots: int, stale_after: float | None, iv: float | None,
            schedule=None, exit_cfg: dict | None = None) -> dict:
    """{state: PROPOSED, ...the setup} or {state: NOT_PROPOSED, reason}. ``books``: {tradingsymbol: Book};
    ``exit_cfg``: config/multileg_certification.yaml ``exits`` (None: read it)."""
    head = {"template": name, "underlying": underlying, "direction": template.get("direction")}
    session = now.astimezone(IST).date()
    picked, why = choose_legs(template, contracts, underlying, session, now, spot, iv, rate, min_days)
    if picked is None:
        return {**head, "state": "NOT_PROPOSED", "reason": why}
    legs, rows, quoted = [], [], []
    for spec, c in zip(template["legs"], picked):
        price, bad = _book_price(books.get(c.tradingsymbol), spec["side"], now, stale_after, schedule)
        if bad:
            return {**head, "state": "NOT_PROPOSED", "reason": f"{c.tradingsymbol}: {bad}"}
        n = float(spec.get("lots", 1)) * lots
        legs.append(sm.Leg(c.option_type, spec["side"], price, int(c.lot_size), n, float(c.strike), c.expiry,
                           exchange=c.kite_exchange, tradingsymbol=c.tradingsymbol))
        rows.append({"side": spec["side"], "type": c.option_type, "strike": float(c.strike), "lots": n,
                     "lot_size": int(c.lot_size), "price": price, "tradingsymbol": c.tradingsymbol,
                     "exchange": c.kite_exchange, "quoted_at": _iso(books[c.tradingsymbol].at)})
        quoted.append(books[c.tradingsymbol].at)
    pay = sm.payoff(legs)
    if pay.get("unavailable"):
        return {**head, "state": "NOT_PROPOSED", "reason": next(iter(pay["unavailable"].values()))}
    oldest = min((q for q in quoted if q is not None), default=None)
    return {**head, "state": "PROPOSED", "expiry": picked[0].expiry.isoformat(), "spot": spot, "iv": iv,
            "legs": rows, "net": pay["net"], "net_rupees": abs(pay["net_premium"]), "max_loss": pay["max_loss"],
            "max_profit": pay["max_profit"], "breakevens": pay["breakevens"], "basis": pay["basis"],
            "exits": mx.paper_exits(template.get("exits"), pay["net"], mx.load() if exit_cfg is None else exit_cfg),
            "priced_at": oldest.isoformat() if oldest else None,
            "price_basis": "bought legs at the live ask, sold legs at the live bid", "_legs": legs}


def fits_budget(max_loss: Any, margin: dict, room: dict | None, free_cash: Any, share: float) -> dict:
    """The advisory fits-budget word (D-006: a label, never a gate): YES when the max loss is at most ``share`` of the
    Room left today AND the Kite margin is at most the free cash; NO when either is over; UNKNOWN when either cannot be
    read (never shown as a yes)."""
    why = []
    loss = _num(max_loss)
    left = _num((room or {}).get("left"))
    if max_loss == sm.UNLIMITED:
        loss_ok, why = False, ["the loss is not capped"]
    elif loss is None:
        loss_ok, why = None, ["max loss unknown"]
    elif (room or {}).get("state") == "NO_LIMIT":
        loss_ok, why = None, ["no daily-loss limit set"]
    elif left is None:
        loss_ok, why = None, [str((room or {}).get("reason") or "today's room unknown")]
    else:
        loss_ok = loss <= share * left
        if not loss_ok:
            why.append("max loss is over today's room")
    final, cash = _num((margin or {}).get("final")), _num(free_cash)
    if (margin or {}).get("state") != "ok" or final is None:
        margin_ok = None
        why.append("margin not read")
    elif cash is None:
        margin_ok = None
        why.append("free cash unknown")
    else:
        margin_ok = final <= cash
        if not margin_ok:
            why.append("margin is over your free cash")
    answer = NO if False in (loss_ok, margin_ok) else YES if loss_ok and margin_ok else UNKNOWN
    return {"answer": answer, "why": why, "room_left": left, "free_cash": cash, "advisory": True, "blocking": False}


def grade_of(name: str, research: dict | None) -> dict:
    """The template's research grade from the multi-leg research report (backtest multileg_research latest.json):
    always NOT CERTIFIED (no multi-leg row is certified; MODELLED premiums are screen-only), with its units and whether
    the research may propose it to the owner. NOT TESTED when no report or row holds it."""
    rows = [r for r in (research or {}).get("rows") or [] if isinstance(r, dict) and r.get("template") == name]
    if not rows:
        return {"grade": NOT_TESTED, "words": "Not tested yet in the multi-leg research", "units": 0}
    units = sum(int(((r.get("splits") or {}).get(s, {}).get("signal") or {}).get("n") or 0)
                for r in rows for s in ("development", "confirmation"))
    proposed = [r["name"] for r in rows if r.get("name") in ((research or {}).get("proposals") or [])]
    modelled = all(r.get("screen_only") for r in rows)
    words = (f"Not certified: research on {units} past units" + (", modelled prices only" if modelled else "")
             + ("; it may be proposed" if proposed else ""))
    return {"grade": NOT_CERTIFIED, "words": words, "units": units, "modelled_only": modelled,
            "may_be_proposed": bool(proposed), "research_version": (research or {}).get("version")}


def attach(proposal: dict, *, margin: dict, room: dict | None, free_cash: Any, events: dict | None,
           research: dict | None, share: float, certification: dict | None = None) -> dict:
    """The proposal with its margin, fits-budget word, event check, research grade (all labels) and its family's
    certification (backtest.multileg_certify.state_for: the paper record in words; ``takeable`` True ONLY when the
    owner's approval of a CERTIFIED record is in force in the gate store, read when the idea is posted)."""
    out = {k: v for k, v in proposal.items() if k != "_legs"}
    out["margin"] = {k: margin.get(k) for k in ("state", "final", "initial", "benefit", "reason", "fetched_at", "note")
                     if margin.get(k) is not None}
    out["fits"] = fits_budget(proposal.get("max_loss"), margin, room, free_cash, share)
    ev = events or {}
    out["events"] = {"state": ev.get("state") or "UNAVAILABLE", "detail": ev.get("detail"),
                     "events": [{"kind": e.get("kind"), "date": e.get("date"), "label": e.get("label")}
                                for e in ev.get("events") or [] if isinstance(e, dict)]}
    out["evidence"] = grade_of(proposal["template"], research)
    cert = dict(certification or {"state": "NOT_CERTIFIED", "words": "Not certified: no paper record yet"})
    cert["takeable"] = cert.get("takeable") is True and cert.get("state") == TAKEABLE
    out["certification"] = cert
    out["takeable"] = cert["takeable"]   # never without the owner's approval record (multileg_certify.takeable)
    return out
