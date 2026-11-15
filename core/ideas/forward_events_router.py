"""T-3552: the forward event feed of open strategies, read by the trades forward view (trades/strategies.py).

GET /api/ideas/forward-events?symbols=SBIN,NIFTY&until=2027-01-28&tradingsymbols=SBIN26NOV800CE
    The dated events from today to ``until`` for these underlyings (shared.contracts.forward_events contract, built by
    ideas.ideas.event_check.forward_feed): expiries from the instrument master (and each symbol's next one), the F&O
    ban list with NSE Clearing's MWPL levels, company results and board meetings, corporate actions, the RBI schedule
    and the official calendar; every source with its status (KNOWN / UNKNOWN with the reason / NOT_COVERED) and the
    instrument-master rows of ``tradingsymbols``. Information only: read-only, never a gate.

GET /api/ideas/event-risk?symbols=NIFTY,SBIN&until=2026-11-24&since=2026-11-13T09:20:00+05:30
    T-3611 step 6: the event inputs of the strategy event risk (shared.contracts.event_risk; built by
    ideas.ideas.event_risk_read.inputs): scheduled events to ``until``, those since ``since`` with the close and ATM IV
    before them, the measured moves on past same-type events from the stored day bars, and the linked news. The trades
    workbench turns them into each held strategy's lines with its own strategy math. Information only.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone
from typing import Callable

from fastapi import APIRouter, HTTPException, Query

_log = logging.getLogger(__name__)
MAX_SYMBOLS = 200   # one strategies read asks for its open underlyings; a bound on the request, not a market value
IV_READ_TIMEOUT_S = 2.0   # one ATM IV history read of the event risk waits this long (then said not recorded)


def _split(text: str | None) -> list[str]:
    return [p.strip().upper() for p in str(text or "").split(",") if p.strip()]


def build_router(ban_store, *, idea_store=None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/event-risk")
    async def event_risk(symbols: str = Query(""), until: str = Query(...), since: str = Query(...)):
        names = _split(symbols)
        if len(names) > MAX_SYMBOLS:
            raise HTTPException(400, f"at most {MAX_SYMBOLS} symbols")
        try:
            end, start = date.fromisoformat(until), datetime.fromisoformat(since)
        except ValueError as exc:
            raise HTTPException(400, "until is a date (YYYY-MM-DD) and since an ISO time with its offset") from exc
        if start.tzinfo is None:
            raise HTTPException(400, "since needs its UTC offset")
        from ideas.ideas import event_risk_read as rd
        from shared.contracts import strategy_math as sm
        at = now()

        def build() -> dict:
            return rd.inputs(names, end, start, at, daily_bars=idea_store.daily_bars if idea_store else (lambda _s: []),
                             news=rd.news_reader(at), iv_before=rd.iv_reader(IV_READ_TIMEOUT_S), cfg=sm.load_config())
        try:
            return await asyncio.to_thread(build)
        except Exception as exc:   # noqa: BLE001 - the caller then says the event read unavailable, never "no event"
            _log.warning("event_risk_failed", extra={"error_class": type(exc).__name__})
            raise HTTPException(503, f"the event risk read could not be built ({type(exc).__name__})") from exc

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
