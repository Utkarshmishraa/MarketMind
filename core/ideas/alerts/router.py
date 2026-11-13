"""T-911: GET /api/ideas/alerts (the one alert read API: Desk, the web app's global alerts and AIAD) and
POST /api/ideas/alerts/{alert_id}/ack. Read and bookkeeping only; nothing here approves, sends or orders."""
from __future__ import annotations

import asyncio
import logging

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ideas import ask_contract
from ideas.alerts import service
from ideas.alerts.model import IST
from shared.observability.service_token import VIEW_ONLY_REFUSAL, from_this_pc

_log = logging.getLogger(__name__)


class AckBody(BaseModel):
    by: str = Field(default="", max_length=200)
    source: str = Field(default="", max_length=200)
    client_ref: str | None = Field(default=None, max_length=120)   # T-3503: one click's own reference; a retry sends it again


class DeliveryRecord(BaseModel):
    key: str = Field(max_length=200)
    action: Literal["NOTIFY_SHOWN", "NOTIFY_CLICKED", "NOTIFY_NOT_SHOWN"]
    reason: str = Field(default="", max_length=120)


class DeliveryBody(BaseModel):
    records: list[DeliveryRecord] = Field(min_length=1, max_length=50)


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

    @router.get("/api/ideas/alerts")
    async def alerts(open: bool = True, day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                     ids: str | None = None, limit: int = 500):
        wanted = [k for k in (ids or "").split(",") if k.strip()] or None
        try:
            return await asyncio.to_thread(_read, open and not day, day, wanted, limit)
        except Exception as exc:
            _log.warning("alerts_read_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Alerts unavailable; check Operations.") from exc

    @router.post("/api/ideas/alerts/{alert_id}/ack")
    async def ack(alert_id: str, body: AckBody | None = None):
        body = body or AckBody()
        if acks is None:
            raise HTTPException(503, "Alert acknowledgements unavailable")
        try:
            return {"ok": True, "ack": await asyncio.to_thread(acks.ack, alert_id, "", "", body.by, body.source,
                                                             client_ref=body.client_ref)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    # T-3102: the Chrome notification record. Owner only, twice: the front door (private.refused, view-only writes) and here
    # the mark only the web server sets.
    @router.get("/api/ideas/alerts/delivery")
    async def delivery(request: Request, key: str | None = Query(default=None, max_length=200)):
        if request.headers.get(ask_contract.OWNER_READ_HEADER) != "1":
            raise HTTPException(403, "Only the owner's own browser can see this.")

        def read() -> dict:
            now = service._now()
            with store.connect() as conn:
                return {"as_of": service._iso(now), **service.delivery_read(conn, now.astimezone(IST).date().isoformat(), key)}
        return await asyncio.to_thread(read)

    @router.post("/api/ideas/alerts/delivery")
    async def delivery_write(request: Request, body: DeliveryBody):
        if not from_this_pc(request.headers):
            raise HTTPException(403, VIEW_ONLY_REFUSAL)

        def write() -> int:
            with store.connect() as conn:
                return sum(service.record_delivery(conn, r.key, r.action, r.reason) for r in body.records)
        return {"ok": True, "recorded": await asyncio.to_thread(write)}

    return router
