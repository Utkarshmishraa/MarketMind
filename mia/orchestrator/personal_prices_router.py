"""GET /api/orchestrator/personal/prices: live prices of the user's open positions for the desk (8 Oct 2026).

Read-only pass-through of the Trade Tracker's `/api/tracker/personal/prices` (price, its source KITE_WS_TICK or the
delayed KITE_REST_POSITIONS snapshot, its age, P&L at that price, and the alert sequence the desk uses to refresh its
alert list at once). The desk reads it about once a second while a position is open and the tab is visible, so it is
small; nothing is computed or written here, and no account body or credential is passed on. Decision support only.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from orchestrator.loopback_url import is_internal_service_url as _loopback, service_client, within

KEEP = ("id", "instrument_token", "tradingsymbol", "exchange", "ltp", "price_at", "source", "age_seconds", "delayed",
        "unrealised", "pnl", "leg_pnl")


def build_router(tracker_url: str | None, transport=None) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/personal/prices")
    async def personal_prices() -> dict[str, Any]:
        if not tracker_url or not _loopback(tracker_url):
            raise HTTPException(503, "Trade Tracker URL not configured as an approved local service address")
        import httpx

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with service_client(3, transport=transport) as client:
                return await client.get(f"{tracker_url.rstrip('/')}/api/tracker/personal/prices")
        try:
            response = await within(call(), 3)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError) as exc:
            raise HTTPException(503, f"Trade Tracker unreachable: {type(exc).__name__}") from exc
        quote = body.get("quote") or {}
        return {"as_of": body.get("as_of"), "alert_seq": body.get("alert_seq"),
                "items": [{k: p.get(k) for k in KEEP} for p in body.get("items") or [] if isinstance(p, dict)],
                "quote": {k: quote.get(k) for k in ("state", "label", "source", "delayed", "age_seconds", "as_of",
                                                     "market", "max_age_seconds")},
                "label": body.get("label"), "mode": "WATCH_ONLY"}

    return router
