"""T-4070 (owner 17 Nov 2026): the basket of Strategy ideas. A SAVED PLAN inside MarketMind: no broker contact, no order code.
The basket never places, modifies or cancels an order; it is display and bookkeeping only.

* ``add``: the owner presses "Add to my basket" on a Strategy idea card: the idea's legs, lots and plan (exits, break-evens,
  proposal prices) are saved once per idea (a second press changes nothing). ``remove`` takes it out (the row is kept,
  status REMOVED).
* ``listing``: every waiting entry re-priced on the live book (a bought leg at the ask, a sold leg at the bid, as the idea was
  proposed): the cost or credit, max loss, max profit, break-evens and (read by the caller) the Kite basket margin, each with
  the time of the quotes; and it says when the idea no longer holds. It holds only what can be shown from the figures:
    - EXPIRED: the expiry has passed;
    - NO_LONGER_HOLDS: at today's prices the most the structure can earn is not above zero (a structure that cannot profit);
    - UNKNOWN: a leg has no usable quote, or is no longer listed (never a "still holds" on a missing price).
  Quotes of the last session are labelled so off-market (shared.session decides: quote_quality OFF_MARKET); a stale in-session
  quote is not used.
* ``paper``: from the add it is followed as a paper position: the value now at the prices a sale would get (a bought leg at
  the bid, a sold leg at the ask) against the proposal prices, gross of charges, labelled PAPER.
* ``copy_legs``: the contract names and quantities to enter in Kite by hand (nothing is sent anywhere).
Not built (owner decision first): a file for Kite's basket import (its format is not documented and needs one sample exported
from the owner's Kite web) and a prefilled basket handed to Kite (an order hand-off: it would change the no-order-code rule).
Pure except the SQLite rows in the caller's connection; every read is passed in.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from typing import Any, Callable

from shared.contracts import strategy_math as sm
from shared.contracts import structure_names as sn
from shared.contracts.money import rupee_price, rupees
from shared.contracts.numeric import finite_number
from shared.session import IST

TABLE = """
CREATE TABLE IF NOT EXISTS strategy_basket (
  basket_id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL UNIQUE, added_at TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('WAITING','REMOVED')), removed_at TEXT, idea_json TEXT NOT NULL);
"""
NEVER_AN_ORDER = "A saved plan only: MarketMind never places, changes or cancels an order. Enter the legs in Kite yourself."
HOLDS, EXPIRED, NO_LONGER_HOLDS, UNKNOWN = "HOLDS", "EXPIRED", "NO_LONGER_HOLDS", "UNKNOWN"
USABLE = ("LIVE", "OFF_MARKET")   # sm.quote_quality labels a price may be shown on


class BasketError(ValueError):
    """The request cannot be saved (HTTP 400/404 by the router)."""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE)


def _slim(idea: dict) -> dict:
    """What the plan keeps: the legs and the figures that define it (no event or news text)."""
    keep = ("template", "underlying", "expiry", "spot", "iv", "legs", "net", "net_rupees", "max_loss", "max_profit",
            "breakevens", "exits", "priced_at", "margin", "certification", "takeable")
    return {k: idea[k] for k in keep if k in idea}


def add(conn: sqlite3.Connection, alert_id: str, now: datetime) -> dict:
    """Save the Strategy idea alert ``alert_id`` to the basket (once: pressing again returns the same entry)."""
    ensure(conn)
    held = conn.execute("SELECT basket_id, status FROM strategy_basket WHERE alert_id=?", (alert_id,)).fetchone()
    if held is not None and held[1] == "WAITING":
        return {"basket_id": held[0], "alert_id": alert_id, "already": True}
    row = conn.execute("SELECT detail_json FROM alerts WHERE alert_id=? AND kind='STRATEGY_IDEA'", (alert_id,)).fetchone()
    if row is None:
        raise BasketError("no Strategy idea with that id")
    try:
        idea = (json.loads(row[0] or "{}") or {}).get("idea") or {}
    except ValueError:
        idea = {}
    if not idea.get("legs") or not idea.get("expiry"):
        raise BasketError("this idea holds no legs to save")
    if str(idea["expiry"])[:10] < now.astimezone(IST).date().isoformat():
        raise BasketError("this idea's expiry has passed")
    stamp = now.astimezone(IST).isoformat()
    if held is not None:   # removed earlier: back in the basket with its first plan
        conn.execute("UPDATE strategy_basket SET status='WAITING', added_at=?, removed_at=NULL, idea_json=? WHERE alert_id=?",
                     (stamp, json.dumps(_slim(idea)), alert_id))
        return {"basket_id": held[0], "alert_id": alert_id, "already": False}
    cur = conn.execute("INSERT INTO strategy_basket (alert_id, added_at, status, idea_json) VALUES (?,?,?,?)",
                       (alert_id, stamp, "WAITING", json.dumps(_slim(idea))))
    return {"basket_id": cur.lastrowid, "alert_id": alert_id, "already": False}


def remove(conn: sqlite3.Connection, basket_id: int, now: datetime) -> dict:
    ensure(conn)
    cur = conn.execute("UPDATE strategy_basket SET status='REMOVED', removed_at=? WHERE basket_id=? AND status='WAITING'",
                       (now.astimezone(IST).isoformat(), int(basket_id)))
    if cur.rowcount == 0:
        raise BasketError("no waiting basket entry with that id")
    return {"basket_id": int(basket_id), "removed": True}


def waiting(conn: sqlite3.Connection) -> list[dict]:
    """The waiting entries. A read: it never creates the table (the first add does), so a GET leaves the database as it was."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='strategy_basket'").fetchone() is None:
        return []
    out = []
    for basket_id, alert_id, added_at, raw in conn.execute(
            "SELECT basket_id, alert_id, added_at, idea_json FROM strategy_basket WHERE status='WAITING' ORDER BY basket_id"):
        try:
            out.append({"basket_id": basket_id, "alert_id": alert_id, "added_at": added_at, "idea": json.loads(raw)})
        except ValueError:
            continue
    return out


def copy_legs(idea: dict) -> list[str]:
    """The contracts to enter in Kite by hand: 'BUY 75 NFO:NIFTY26NOV25000CE (1 lot)' per leg."""
    out = []
    for leg in idea.get("legs") or []:
        lots = float(leg.get("lots") or 0)
        qty = int(round(lots * int(leg.get("lot_size") or 0)))
        name = f"{leg.get('exchange') or 'NFO'}:{leg.get('tradingsymbol')}"
        out.append(f"{leg['side']} {qty} {name} ({lots:g} lot{'s' if lots != 1 else ''})")
    return out


def _price(book, side: str, now: datetime, stale_after: float | None, schedule) -> tuple[float | None, str | None, str | None]:
    """(price, None, quality) or (None, why, None): the side's marketable price from one book, on LIVE or OFF_MARKET quality."""
    if book is None:
        return None, "no quote", None
    bid, ask = finite_number(book.bid), finite_number(book.ask)
    if not bid or not ask or bid <= 0 or ask <= 0 or ask < bid:
        return None, "no two-sided quote", None
    quality = sm.quote_quality(sm.Quote((bid + ask) / 2, book.at), now, stale_after_seconds=stale_after, schedule=schedule)
    if quality not in USABLE:
        return None, f"quote {quality.lower().replace('_', ' ')}", None
    return (ask if side == "BUY" else bid), None, quality


def reprice(entry: dict, books: dict, now: datetime, *, stale_after: float | None, schedule=None,
            margin: Callable[[list], dict] | None = None) -> dict:
    """One waiting entry re-priced: {entry, now: {...}, holds, paper, copy_legs, never_an_order}. ``books``:
    {TRADINGSYMBOL: propose.Book}; ``margin``: legs -> the Kite basket margin read (None: not asked)."""
    idea = entry["idea"]
    today = now.astimezone(IST).date()
    expiry = date.fromisoformat(str(idea["expiry"])[:10])
    structure = sn.structure_of_template(idea["template"])
    base = {"basket_id": entry["basket_id"], "alert_id": entry["alert_id"], "added_at": entry["added_at"],
            "name": f"{idea['underlying']} {sn.name_of(structure)}", "structure": structure, "expiry": idea["expiry"],
            "plan": {k: idea.get(k) for k in ("net", "net_rupees", "max_loss", "max_profit", "breakevens", "exits", "priced_at")},
            "copy_legs": copy_legs(idea), "never_an_order": NEVER_AN_ORDER}
    if expiry < today:
        return {**base, "now": None, "paper": None, "holds": {"state": EXPIRED, "reasons": [f"expired on {expiry:%d %b}"]}}
    entry_legs, exit_legs, why, times, qualities = [], [], [], [], set()
    for leg in idea["legs"]:
        book = books.get(str(leg.get("tradingsymbol") or "").upper())
        buy_price, bad, quality = _price(book, leg["side"], now, stale_after, schedule)
        flip = "SELL" if leg["side"] == "BUY" else "BUY"
        sell_price, bad_exit, _ = _price(book, flip, now, stale_after, schedule)
        if bad or bad_exit:
            why.append(f"{leg.get('tradingsymbol')}: {bad or bad_exit}")
            continue
        qualities.add(quality)
        times.append(book.at)
        entry_legs.append(sm.Leg(leg["type"], leg["side"], buy_price, int(leg["lot_size"]), float(leg["lots"]), float(leg["strike"]),
                                 expiry, exchange=leg.get("exchange"), tradingsymbol=leg.get("tradingsymbol")))
        exit_legs.append(sell_price)
    if why or len(entry_legs) != len(idea["legs"]):
        return {**base, "now": None, "paper": None, "holds": {"state": UNKNOWN, "reasons": why or ["no quotes"]}}
    pay = sm.payoff(entry_legs)
    oldest = min((t for t in times if t is not None), default=None)
    now_figures = {"net": pay["net"], "net_rupees": abs(pay["net_premium"]), "max_loss": pay["max_loss"],
                   "max_profit": pay["max_profit"], "breakevens": pay["breakevens"],
                   "priced_at": oldest.isoformat() if oldest else None,
                   "price_label": "last session's prices" if qualities == {"OFF_MARKET"} else "live bid and ask",
                   "margin": margin(entry_legs) if margin is not None else None}
    reasons = []
    profit = pay["max_profit"]
    state = HOLDS
    if isinstance(profit, (int, float)) and profit <= 0:
        state, reasons = NO_LONGER_HOLDS, ["at today's prices the most it can earn is not above zero"]
    paper_pnl = round(sum(leg.signed_quantity * (x - leg.price) for leg, x in zip(
        [sm.Leg(l["type"], l["side"], float(l["price"]), int(l["lot_size"]), float(l["lots"]), float(l["strike"]), expiry)
         for l in idea["legs"]], exit_legs)), 2)
    paper = {"label": "PAPER", "pnl": paper_pnl, "basis": "value now at the prices a sale would get (bought legs at the bid, "
             "sold legs at the ask) against the proposal prices, before charges"}
    return {**base, "now": now_figures, "holds": {"state": state, "reasons": reasons}, "paper": paper}


def listing(conn: sqlite3.Connection, now: datetime, read_books: Callable[[list[str]], dict], *, stale_after: float | None,
            schedule=None, margin: Callable[[list], dict] | None = None) -> dict:
    """The waiting basket, each entry re-priced. ``read_books``: tradingsymbols -> {TRADINGSYMBOL: Book} (one read for all)."""
    entries = waiting(conn)
    symbols = sorted({str(leg.get("tradingsymbol") or "").upper() for e in entries for leg in e["idea"].get("legs") or []
                      if str(e["idea"].get("expiry"))[:10] >= now.astimezone(IST).date().isoformat()})
    books = read_books(symbols) if symbols else {}
    return {"as_of": now.astimezone(IST).isoformat(), "never_an_order": NEVER_AN_ORDER,
            "items": [reprice(e, books, now, stale_after=stale_after, schedule=schedule, margin=margin) for e in entries]}


def words(item: dict) -> list[str]:
    """The entry in plain lines (for the page): what it was, what it costs now, whether it still holds."""
    now, plan, holds = item.get("now"), item["plan"], item["holds"]
    lines = [f"{item['name']} · {holds['state'].lower().replace('_', ' ')}"]
    if now:
        lines.append(f"Now {'credit' if now['net'] == 'CREDIT' else 'cost'} {rupees(now['net_rupees'])} against "
                     f"{rupees(plan.get('net_rupees'))} when you added it ({now['price_label']})")
        lines.append(f"Max loss {rupees(now['max_loss'], unknown='not capped')} · max profit "
                     f"{rupees(now['max_profit'], unknown='not capped')} · break-evens "
                     + " and ".join(rupee_price(x) for x in now["breakevens"]))
    lines += holds["reasons"]
    return lines
