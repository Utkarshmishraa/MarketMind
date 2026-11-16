"""Owner 16 Nov 2026 ("make it work now": hedges for holdings on Ideas): the owner's holdings with whether each one is
already protected, read by the ideas service's hedge producer over HTTP (ideas never reads the broker or this database).

GET HEDGE_READ_PATH answers {state, as_of, holdings: [{symbol, quantity, avg_price, ltp, hedged, hedge}], reason}:
* the holdings are the Tracker's own read-only holdings read (PersonalTracker._read_holdings, the server's
  /zerodha/holdings), the main book's account only;
* ``hedged`` is True when the one protective-hedge rule (trades.hedges.find: a long stock with long puts covering its
  quantity on the same underlying) pairs the holding with the book's open option legs, so Ideas never suggests a hedge
  the owner already holds. ``hedge`` names the protection in words.
A failed holdings read is the answer's reason (state NOT_READ), never an empty book. Read-only: nothing here places,
modifies or cancels an order, and nothing is approved or sized.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx

from trades import hedges
from trades.at_open import holding_legs
from shared.contracts.numeric import parse_number

HEDGE_READ_PATH = "/api/trades/personal/holdings/hedge-read"


def _book_options(items: list[dict]) -> list[dict]:
    """The main book's open option legs (a tracked account's legs never protect the owner's holdings)."""
    return [i for i in items or [] if isinstance(i, dict) and not i.get("account")
            and str(i.get("status") or "").upper() == "OPEN" and str(i.get("kind") or "").upper() == "OPTION"]


def hedge_read(rows: list[dict] | None, items: list[dict] | None, now: datetime, read_error: str | None = None) -> dict:
    """Pure: the answer from the holdings rows and the positions view's items."""
    if rows is None:
        return {"state": "NOT_READ", "as_of": now.isoformat(), "holdings": [],
                "reason": f"your holdings were not read ({read_error or 'no answer'})"}
    legs = holding_legs(rows)
    found = hedges.find(legs + _book_options(items or []))
    covered = {}
    for group in found:
        for base in group["base"]:
            if str(base.get("id") or "").startswith("holding:"):
                covered[base["tradingsymbol"]] = " + ".join(str(p.get("tradingsymbol") or p.get("name") or "")
                                                            for p in group["protection"])
    by_symbol = {str(r.get("symbol") or r.get("tradingsymbol") or "").strip().upper(): r for r in rows
                 if isinstance(r, dict)}
    out = []
    for leg in legs:
        symbol = leg["tradingsymbol"]
        row = by_symbol.get(symbol) or {}
        out.append({"symbol": symbol, "quantity": leg["quantity"],
                    "avg_price": parse_number(row.get("avgPrice") or row.get("average_price")),
                    "ltp": parse_number(row.get("ltp") or row.get("last_price")),
                    "hedged": symbol in covered, "hedge": covered.get(symbol)})
    return {"state": "OK", "as_of": now.isoformat(), "holdings": out, "reason": None}


def hedge_read_router(tracker):
    """GET HEDGE_READ_PATH over the Tracker's holdings read and its open positions view."""
    from fastapi import APIRouter
    router = APIRouter()

    @router.get(HEDGE_READ_PATH)
    async def holdings_hedge_read() -> dict:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=1.0),
                                     headers={"X-MarketMind-Caller": "trades-hedge-read"}) as client:
            rows, error = await tracker._read_holdings(client)
        try:
            items = (await asyncio.to_thread(tracker.positions)).get("items") or []
        except Exception as exc:  # noqa: BLE001 - no positions view: no holding counts as hedged, said in the reason
            return {**hedge_read(rows, [], datetime.now(timezone.utc), error),
                    "positions_reason": f"open positions not read ({type(exc).__name__}): no holding is marked hedged"}
        return hedge_read(rows, items, datetime.now(timezone.utc), error)

    return router
