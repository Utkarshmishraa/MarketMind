"""R-101: GET /api/ideas/alerts/history?date=, GET /alerts/history.csv?date=, POST /alerts/history/marks and
GET / POST /api/ideas/ui-prefs/alert-cap. Study and display state only; nothing here approves, alerts or orders.
Contract: ideas/alert_history.py."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ideas.alert_history import HistoryError, parse_day
from ideas.http_perf import json_off_loop, off_loop_json
from shared.observability.step_timing import SERVER_TIMING, StepTimer

_log = logging.getLogger(__name__)


class Mark(BaseModel):
    event_id: str = Field(max_length=200)
    state: str = Field(max_length=16)


class CapBody(BaseModel):
    value: int | None = None
    source: str = Field(default="", max_length=40)


def build_router(history) -> APIRouter:
    router = APIRouter()

    async def run(fn, *args):
        try:
            return await asyncio.to_thread(fn, *args)
        except HistoryError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            _log.warning("alert_history_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Alert history unavailable; check Operations.") from exc

    def day_of(value: str | None) -> str:
        try:
            return parse_day(value, datetime.now(timezone.utc))
        except HistoryError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.get("/api/ideas/alerts/history")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def listing(date: str | None = None):
        steps = StepTimer()   # T-3065: a slow read names its step (http_request steps_ms, T-1928)
        response = await json_off_loop(await run(history.day, day_of(date), True, steps))
        steps.lap("encode")
        response.headers[SERVER_TIMING] = steps.header()
        return response

    @router.get("/api/ideas/ui-prefs/alert-cap")
    async def cap():
        return await run(history.cap)

    @router.post("/api/ideas/ui-prefs/alert-cap")
    async def set_cap(body: CapBody):
        return await run(history.set_cap, body.value, body.source or "dashboard")

    return router
