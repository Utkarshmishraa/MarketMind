"""GET /api/orchestrator/observed-signals (T-333 / R-098): the Observed-signals live board. Read model only; there is
deliberately NO write route here (an observed signal can never be approved, rejected or acted on from this board)."""
from __future__ import annotations

from datetime import time as dtime
from pathlib import Path

from fastapi import APIRouter, Query

from orchestrator.observed_signals import DEFAULT_EXIT, ObservedSignals


def build_router(live, *, settings_path: Path | None = None, engine_url: str | None = None, clock=None,
                 ltp_fetch=None) -> APIRouter:
    router = APIRouter()

    def window_end() -> dtime:
        from orchestrator.signal_router import engine_settings        # same yaml reader the gateway uses
        try:
            return engine_settings(settings_path)["window"][1]
        except Exception:
            return DEFAULT_EXIT

    service = ObservedSignals(live, window_end=window_end, clock=clock, ltp_fetch=ltp_fetch, engine_url=engine_url)

    @router.get("/api/orchestrator/observed-signals")
    async def observed_signals(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        return await service.view(date)

    return router
