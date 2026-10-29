"""GET /api/orchestrator/observed-signals (T-333 / R-098): the Observed-signals live board. Read model only; there is
deliberately NO write route here (an observed signal can never be approved, rejected or acted on from this board)."""
from __future__ import annotations

from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from fastapi import APIRouter, Query, Request

from orchestrator.http_perf import json_off_loop
from orchestrator.observed_signals import DEFAULT_EXIT, Bar, ObservedSignals


def kite_bars_fetch(ideas_service):
    """T-560: (token, start, end) -> closed 1-minute bars of the underlying, from the idea passes' own bar cache when it
    already covers the walk, else one Kite history read through the ideas service's rate limiter (no cache write)."""
    async def fetch(token: int, start: datetime, end: datetime) -> list[Bar]:
        cached = [b for b in ideas_service.cache.bars(token, "1m", start) if b.ts < end]
        if not cached or cached[-1].ts + timedelta(minutes=1) < end:
            cached = [b for b in await ideas_service._history(token, "1m", start, end, urgent=False) if b.ts < end]
        return [Bar(b.ts, b.open, b.high, b.low, b.close) for b in cached]
    return fetch


def build_router(live, *, settings_path: Path | None = None, engine_url: str | None = None, clock=None,
                 ltp_fetch=None, bars_fetch=None, ideas_service=None) -> APIRouter:
    router = APIRouter()
    if bars_fetch is None and ideas_service is not None:
        bars_fetch = kite_bars_fetch(ideas_service)

    def window_end() -> dtime:
        from orchestrator.signal_router import engine_settings        # same yaml reader the gateway uses
        try:
            return engine_settings(settings_path)["window"][1]
        except Exception:
            return DEFAULT_EXIT

    service = ObservedSignals(live, window_end=window_end, clock=clock, ltp_fetch=ltp_fetch, engine_url=engine_url,
                              bars_fetch=bars_fetch)

    @router.get("/api/orchestrator/observed-signals")
    async def observed_signals(request: Request, date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        if service.bars_fetch is None:   # T-560: the app's ideas service (set in create_app) supplies the 1m bars
            ideas = getattr(request.app.state, "ideas_service", None)
            if ideas is not None:
                service.bars_fetch = kite_bars_fetch(ideas)
        # T-2251: the ~180 KB body encoded in a worker thread (FastAPI encodes a returned dict on the event loop)
        return await json_off_loop(await service.view(date))

    router.observed_service = service   # T-953: the lifespan's outcome worker stores what this read only shows
    router.observed_bars = lambda ideas: kite_bars_fetch(ideas)   # ... with the same 1m bar source as this read
    return router
