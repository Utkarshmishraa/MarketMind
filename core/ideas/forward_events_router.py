"""T-3552: the forward event feed of open strategies, read by the trades forward view (trades/strategies.py).

GET /api/ideas/forward-events?symbols=SBIN,NIFTY&until=2027-01-28&tradingsymbols=SBIN26NOV800CE
    The dated events from today to ``until`` for these underlyings (shared.contracts.forward_events contract, built by
    ideas.ideas.event_check.forward_feed): expiries from the instrument master (and each symbol's next one), the F&O
    ban list with NSE Clearing's MWPL levels, company results and board meetings, corporate actions, the RBI schedule
    and the official calendar; every source with its status (KNOWN / UNKNOWN with the reason / NOT_COVERED) and the
    instrument-master rows of ``tradingsymbols``. Information only: read-only, never a gate.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone
from typing import Callable

from fastapi import APIRouter, HTTPException, Query

_log = logging.getLogger(__name__)
MAX_SYMBOLS = 200   # one strategies read asks for its open underlyings; a bound on the request, not a market value


def _split(text: str | None) -> list[str]:
    return [p.strip().upper() for p in str(text or "").split(",") if p.strip()]


def build_router(ban_store, *, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/forward-events")
    async def forward_events(symbols: str = Query(""), until: str = Query(...), tradingsymbols: str = Query("")):
        names, contracts = _split(symbols), _split(tradingsymbols)
        if len(names) > MAX_SYMBOLS or len(contracts) > MAX_SYMBOLS:
            raise HTTPException(400, f"at most {MAX_SYMBOLS} symbols and {MAX_SYMBOLS} contracts")
        try:
            end = date.fromisoformat(until)
        except ValueError as exc:
            raise HTTPException(400, "until must be a date (YYYY-MM-DD)") from exc
        from ideas.ideas.event_check import forward_feed
        try:
            return await asyncio.to_thread(forward_feed, names, end, now=now(), ban_store=ban_store,
                                           tradingsymbols=contracts)
        except Exception as exc:   # noqa: BLE001 - the caller then says every source UNKNOWN, never "no event"
            _log.warning("forward_events_failed", extra={"error_class": type(exc).__name__})
            raise HTTPException(503, f"the forward event feed could not be built ({type(exc).__name__})") from exc

    return router
