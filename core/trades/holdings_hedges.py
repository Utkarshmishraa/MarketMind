"""Owner 16 Nov 2026 ("make it work now": hedges for holdings on Ideas): the owner's holdings with whether each one is
already protected, read by the ideas service's hedge producer over HTTP (ideas never reads the broker or this database).

GET HEDGE_READ_PATH answers {state, as_of, account, holdings: [{symbol, quantity, avg_price, ltp, hedged, hedge,
account}], reason}:
* the holdings are the Tracker's own read-only holdings read (PersonalTracker._read_holdings, the server's
  /zerodha/holdings) of ONE Kite account: ``?account=`` (a, b or a registered id; none = the main book's). T-3847
  (17 Nov 2026: the read named "the main book" served Account A's one holding while the main Account B held 13): the
  account is always asked by name, and the answer and every row say which account it is;
* ``hedged`` is True when the one protective-hedge rule (trades.hedges.find: a long stock with long puts covering its
  quantity on the same underlying) pairs the holding with THAT account's open option legs (two accounts' legs never
  protect each other), so Ideas never suggests a hedge the owner already holds. ``hedge`` names the protection in words.
  ``?account=both``: each account's own answer under ``accounts``, side by side, never one mixed list.
A failed holdings read is the answer's reason (state NOT_READ), never an empty book. Read-only: nothing here places,
modifies or cancels an order, and nothing is approved or sized.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx

from shared.contracts.kite_session import (ACCOUNT_CHOICE_PATTERN, BOTH, PRIMARY_ACCOUNT, account_meta, account_scope,
                                           book_account, item_account)
from shared.contracts.numeric import parse_number
from trades import hedges
from trades.at_open import holding_legs

HEDGE_READ_PATH = "/api/trades/personal/holdings/hedge-read"


def _account_options(items: list[dict], account: str) -> list[dict]:
    """``account``'s open option legs (T-3847: by the leg's own account, never "the legs without a tag")."""
    return [i for i in items or [] if isinstance(i, dict) and item_account(i) == account
            and str(i.get("status") or "").upper() == "OPEN" and str(i.get("kind") or "").upper() == "OPTION"]


def hedge_read(rows: list[dict] | None, items: list[dict] | None, now: datetime, read_error: str | None = None,
               account: str | None = None) -> dict:
    """Pure: one account's answer (``account``, default the main book's) from its holdings rows and the positions view's
    items (only that account's option legs count)."""
    account = account or book_account().id
    meta = account_meta(account)
    if rows is None:
        return {"state": "NOT_READ", "as_of": now.isoformat(), "account": meta, "holdings": [],
                "reason": f"{meta['label']}: holdings were not read ({read_error or 'no answer'})"}
    legs = holding_legs(rows)
    found = hedges.find(legs + _account_options(items or [], account))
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
                    "hedged": symbol in covered, "hedge": covered.get(symbol), "account": meta})
    return {"state": "OK", "as_of": now.isoformat(), "account": meta, "holdings": out, "reason": None}


def hedge_read_router(tracker):
    """GET HEDGE_READ_PATH over the Tracker's holdings read and its open positions view."""
    from fastapi import APIRouter, HTTPException, Query
    router = APIRouter()

    @router.get(HEDGE_READ_PATH)
    async def holdings_hedge_read(account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict:
        try:
            ids = account_scope(account)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        reads = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=1.0),
                                     headers={"X-MarketMind-Caller": "trades-hedge-read"}) as client:
            for one in ids:   # each account's own holdings, on its own key
                reads[one] = await tracker._read_holdings(client, None if one == PRIMARY_ACCOUNT else one)
        now = datetime.now(timezone.utc)
        try:
            items, extra = (await asyncio.to_thread(tracker.positions)).get("items") or [], {}
        except Exception as exc:  # noqa: BLE001 - no positions view: no holding counts as hedged, said in the reason
            items, extra = [], {"positions_reason": f"open positions not read ({type(exc).__name__}): no holding is "
                                                   "marked hedged"}
        answers = [{**hedge_read(rows, items, now, error, one), **extra} for one, (rows, error) in reads.items()]
        if (account or "").strip().lower() != BOTH:
            return answers[0]
        states = {a["state"] for a in answers}
        return {"state": states.pop() if len(states) == 1 else "PARTLY_READ", "as_of": now.isoformat(),
                "accounts": answers, "reason": "; ".join(a["reason"] for a in answers if a.get("reason")) or None}

    return router
