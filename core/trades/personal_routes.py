"""The personal-trades routes of the trades service (moved out of personal_trades.py for the Trades page rebuild,
owner 8 Nov 2026). Read-only towards the broker: no route places, modifies or cancels an order."""
from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, account_meta, account_scope, item_account
from trades.personal_trades import PersonalTracker
from trades.personal_config import SOURCE
from shared.contracts.numeric import parse_number
from trades.view_parts import tally
from trades.wire import conditional_json, conditional_wire, json_bytes, service_reader


def range_by_account(body: dict, ids: tuple[str, ...]) -> dict:
    """T-3419: a closed-range answer cut to the chosen accounts: each leg names its ``account`` (id, letter, label,
    role) and ``accounts`` holds each account's own summary over its own legs (the one place the range's sums are
    made; the page only says them)."""
    items = [{**i, "account": account_meta(item_account(i))}
             for i in body.get("items") or [] if item_account(i) in ids]

    def net(i: dict) -> float | None:
        value = parse_number(i.get("net_since_entry"))
        return value if value is not None else parse_number(i.get("net_pnl"))
    summaries = [{"account": account_meta(a),
                  **tally([{"net": net(i)} for i in items if i["account"]["id"] == a])} for a in ids]
    return {**body, "items": items, "accounts": summaries}


def personal_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/personal/positions")
    async def personal_positions(request: Request, status: str = Query(default="open", pattern="^(open|closed|all)$"),
                                 open_only: bool = False) -> Any:
        """``status=open`` (default, T-253: live views show open positions only) | closed | all, or
        ``open_only=true`` (= status=open). The ``day`` block is the single source of the day's numbers.
        T-2258: readers share one build per ``PERSONAL_POSITIONS_SHARED_SECONDS``. T-3833: a browser read shares it
        too (it was built per request: p95 1,383 ms), but only a body built inside that window and after the last
        announced change, or a build asked for after it; never the older body a service read may be answered with."""
        status = "open" if open_only else status
        if tracker.cfg.positions_shared_seconds > 0:
            return Response(content=await tracker.shared_positions(status, fresh=not service_reader(request)),
                            media_type="application/json")
        return await asyncio.to_thread(tracker.positions, None, status)

    @router.get("/api/trades/personal/prices")
    async def personal_prices() -> dict[str, Any]:
        """Open positions' live price (Kite stream) or the delayed REST snapshot, its age, P&L at that price and the
        alert sequence. Small and cheap: the UI reads it every second while a position is open (8 Oct 2026)."""
        return await asyncio.to_thread(tracker.live_prices)

    @router.get("/api/trades/personal/day")
    async def personal_day() -> dict[str, Any]:
        """The one day summary (trades = completed legs, realised, unrealised, total, entries vs limit)."""
        body = await asyncio.to_thread(tracker.positions, None, "open")
        return {"as_of": body["as_of"], "source": SOURCE, **body["day"]}

    @router.get("/api/trades/personal/closed")
    async def personal_trades(request: Request, from_: date = Query(alias="from"), to: date = Query(),
                              account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> Response:
        """Closed legs of the range, each whole (the server-side readers: risk budget, day review, archive); one leg is
        GET /api/trades/personal/closed/{id}. ETag / 304 on both. T-3419: with ``account`` (a | b | both, as the
        page's selector) only the chosen accounts' legs, each labelled, and each account's own range summary (count,
        won, lost, net after charges) under ``accounts``: never one mixed total."""
        if to < from_:
            raise HTTPException(422, "'to' is before 'from'")
        try:
            ids = account_scope(account) if account is not None else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        raw, etag = await asyncio.to_thread(tracker.closed_trades_wire, from_, to)
        if ids is None:
            return conditional_wire(request, raw, etag)
        return conditional_wire(request, json_bytes(range_by_account(json.loads(raw), ids)),
                                f'{etag[:-1]}-{"+".join(ids)}"' if etag.endswith('"') else f"{etag}-{'+'.join(ids)}")

    @router.get("/api/trades/personal/closed/{position_id}")
    async def personal_trade(request: Request, position_id: str) -> Response:
        """T-2241: one closed leg's whole file (execution facts, fills, full review, levels at entry, charge parts)."""
        body = await asyncio.to_thread(tracker.closed_trade, position_id)
        if body is None:
            raise HTTPException(404, "closed trade not found")
        return conditional_json(request, body, "trade")

    @router.post("/api/trades/personal/positions/{position_id}/plan")
    async def personal_plan(position_id: str, body: dict = Body(...)) -> dict[str, Any]:
        """Record the user's own plan for an OPEN position: stop, optional targets, exit_at ('HH:MM' IST), source.
        On an own trade it drives the stop / target / plan-exit alerts (T-1906)."""
        try:
            out = await asyncio.to_thread(tracker.set_plan, position_id, body.get("stop"), body.get("targets"),
                                          None, body.get("exit_at"), body.get("source"))
            tracker.changed("plan")
            return out
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/api/trades/personal/sync")
    async def personal_sync() -> dict[str, Any]:
        """Force one read (cross-site guard applies; rate-limited by PERSONAL_SYNC_MIN_SECONDS)."""
        import time as _time
        now = _time.monotonic()
        if tracker._last_manual is not None and now - tracker._last_manual < tracker.cfg.sync_min_seconds:
            raise HTTPException(429, "Sync requested too soon; try again shortly")
        tracker._last_manual = now
        return await tracker.sync_once()

    @router.post("/api/trades/personal/sync-request", status_code=202)
    async def personal_sync_request() -> dict[str, Any]:
        """T-914: The server calls this right after a new Kite token is saved. Returns at once; the worker reads on its next
        pass (cross-site guard applies; debounced by PERSONAL_SYNC_MIN_SECONDS; no body, no credentials)."""
        return tracker.request_sync()

    @router.get("/api/trades/personal/day-archive")
    async def personal_day_archive(day: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        """T-3023: the session's account rows the nightly Kite archive copies (trades.day_archive), read-only; a
        table the store does not have yet is null. Owner-only through the front door (the personal reads)."""
        from trades.day_archive import day_rows
        return {"day": day, "datasets": await asyncio.to_thread(day_rows, tracker.repo, day)}

    return router
