"""The personal-trades routes of the trades service (moved out of personal_trades.py for the Trades page rebuild,
owner 8 Nov 2026). Read-only towards the broker: no route places, modifies or cancels an order."""
from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

from trades.personal_trades import SOURCE, PersonalTracker
from trades.wire import conditional_json, conditional_wire, service_reader


def personal_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/personal/positions")
    async def personal_positions(request: Request, status: str = Query(default="open", pattern="^(open|closed|all)$"),
                                 open_only: bool = False) -> Any:
        """``status=open`` (default, T-253: live views show open positions only) | closed | all, or
        ``open_only=true`` (= status=open). The ``day`` block is the single source of the day's numbers.
        T-2258: other services' reads share one build per ``PERSONAL_POSITIONS_SHARED_SECONDS``; a browser read is
        built for it."""
        status = "open" if open_only else status
        if tracker.cfg.positions_shared_seconds > 0 and service_reader(request):
            return Response(content=await tracker.shared_positions(status), media_type="application/json")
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
                              view: str = Query(default="full", pattern="^(full|list)$")) -> Response:
        """Closed legs of the range; ``view=list`` (T-2241, the Trades page) = each leg's list facts only, the whole
        leg is GET /api/trades/personal/closed/{id}. ETag / 304 on both."""
        if to < from_:
            raise HTTPException(422, "'to' is before 'from'")
        raw, etag = await asyncio.to_thread(tracker.closed_trades_wire, from_, to, view)
        return conditional_wire(request, raw, etag)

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

    @router.post("/api/trades/personal/positions/{position_id}/idea-link")
    async def personal_idea_link(position_id: str, body: dict = Body(...)) -> dict[str, Any]:
        """Store or remove the user's annotation linking a personal position to an idea; no trade action occurs."""
        try:
            out = await asyncio.to_thread(tracker.record_idea_link, position_id, body)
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

    return router
