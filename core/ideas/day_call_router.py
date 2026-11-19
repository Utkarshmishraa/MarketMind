"""GET /api/ideas/day-type: Home's day-type call card (ideas.day_call). RESEARCH, read-only, UNCALIBRATED counts: the stored night table
(shared.contracts.night_results ``day_state``) and today's NIFTY 50 5-minute bars the service already holds; nothing is read from a
broker. It never alerts, gates, approves or sizes anything."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Callable

from fastapi import APIRouter

from ideas import clock as clk, day_call
from shared.contracts import night_results

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup


def build_router(bars_of: Callable[[datetime], list], now: Callable[[], datetime] = clk.now) -> APIRouter:
    """``bars_of(start)``: NIFTY 50's 5-minute bars the ideas service holds from ``start`` (IST day start)."""
    router = APIRouter()

    @router.get("/api/ideas/day-type")
    async def day_type_read() -> dict:
        at = now()
        body = await asyncio.to_thread(night_results.read, night_results.DAY_STATE)
        try:
            day_start = at.astimezone(clk.IST).replace(hour=0, minute=0, second=0, microsecond=0)
            bars = await asyncio.to_thread(bars_of, day_start) if body else []
            return await asyncio.to_thread(day_call.card, body, bars, at)
        except Exception as exc:  # noqa: BLE001 - stated on the card, never an invented call
            log.warning("day_type_card_failed", exc_info=True)
            return {**day_call.card(None, [], at), "state": "UNAVAILABLE", "note": f"The day-type call could not be read ({type(exc).__name__})."}
    return router
