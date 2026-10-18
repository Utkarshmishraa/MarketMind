"""T-911: GET /api/orchestrator/alerts (the one alert read API: Desk, the web app's global alerts and AIAD) and
POST /api/orchestrator/alerts/{alert_id}/ack. Read and bookkeeping only; nothing here approves, sends or orders."""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from orchestrator.alerts import service

_log = logging.getLogger(__name__)


class AckBody(BaseModel):
    by: str = Field(default="", max_length=200)
    source: str = Field(default="", max_length=200)


def build_router(store, acks=None) -> APIRouter:
    """``store`` = the live IdeaStore (its database holds the inbox and the alerts); ``acks`` = AlertAcks (the existing
    POST /alerts/ack path), so both ack routes write through the same service function."""
    router = APIRouter()

    def _read(open_only: bool, day: str | None, ids: list[str] | None, limit: int) -> dict:
        with store.connect() as conn:
            items = service.read(conn, open_only=open_only, day=day, ids=ids, limit=limit)
        return {"as_of": service._iso(service._now()), "open_only": open_only, "day": day, "count": len(items),
                "items": items, "contract": "T-911 one alert service: alert_id = sha256(kind|subject|session)[:24]; "
                "alert_key adds #n after a re-fire; data_age_s = age of the data when it fired; expires_at = TTL",
                "disclaimer": "Decision support only. Nothing here places, modifies or cancels an order."}

    @router.get("/api/orchestrator/alerts")
    async def alerts(open: bool = True, day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                     ids: str | None = None, limit: int = 500):
        wanted = [k for k in (ids or "").split(",") if k.strip()] or None
        try:
            return await asyncio.to_thread(_read, open and not day, day, wanted, limit)
        except Exception as exc:
            _log.warning("alerts_read_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Alerts unavailable; check Operations.") from exc

    @router.post("/api/orchestrator/alerts/{alert_id}/ack")
    async def ack(alert_id: str, body: AckBody | None = None):
        body = body or AckBody()
        if acks is None:
            raise HTTPException(503, "Alert acknowledgements unavailable")
        try:
            return {"ok": True, "ack": await asyncio.to_thread(acks.ack, alert_id, "", "", body.by, body.source)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router
