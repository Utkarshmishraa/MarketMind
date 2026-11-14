"""T-283: POST /api/ideas/alerts/ack, POST /alerts/snooze, GET /alerts/acks and GET /api/ideas/session/mode.
Bookkeeping and display state only; nothing here approves, alerts or orders. Contract: ideas/alert_acks.py."""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ideas import session_mode
from ideas.alert_acks import AckError, CriticalSnoozeRefused

_log = logging.getLogger(__name__)


class AckBody(BaseModel):
    key: str = Field(max_length=200)
    symbol: str = Field(default="", max_length=200)
    kind: str = Field(default="", max_length=200)
    tier: str | None = Field(default=None, max_length=32)
    by: str = Field(default="", max_length=200)
    source: str = Field(default="", max_length=200)
    client_ref: str | None = Field(default=None, max_length=120)   # T-3503: one click's own reference; a retry sends it again


class SnoozeBody(AckBody):
    minutes: int | str   # one of the allowed minutes, or "session_end" (T-2037: until today's session ends)


class DismissBody(BaseModel):
    alert_ids: list[str] = Field(min_length=1, max_length=200)
    by: str = Field(default="", max_length=200)
    source: str = Field(default="", max_length=200)


def build_router(acks) -> APIRouter:
    router = APIRouter()

    async def run(fn, *args, **kw):
        try:
            return await asyncio.to_thread(fn, *args, **kw)
        except CriticalSnoozeRefused as exc:
            raise HTTPException(409, str(exc)) from exc
        except AckError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            _log.warning("alert_acks_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Alert acknowledgements unavailable; check Operations.") from exc

    @router.post("/api/ideas/alerts/ack")
    async def ack(body: AckBody):
        return {"ok": True, "ack": await run(acks.ack, **body.model_dump())}

    @router.post("/api/ideas/alerts/snooze")
    async def snooze(body: SnoozeBody):
        return {"ok": True, "ack": await run(acks.snooze, **body.model_dump())}

    @router.post("/api/ideas/alerts/dismiss")
    async def dismiss(body: DismissBody):
        """T-2037: clear alerts from the live list (kept in history); a critical alert on a position is acknowledged."""
        return {"ok": True, **await run(acks.dismiss, **body.model_dump())}

    @router.get("/api/ideas/alerts/acks")
    async def listing(events: bool = False, limit: int = 500, keys: str | None = None):
        """``keys`` (comma separated event ids) looks those alerts up directly, with no age limit (T-366)."""
        return await run(acks.current, events, limit, [k for k in (keys or "").split(",") if k.strip()] or None)

    @router.get("/api/ideas/session/mode")
    async def mode():
        return session_mode.mode()

    return router
