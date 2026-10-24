"""GET /api/orchestrator/nifty-context (T-409 / U1): the NIFTY market-context card, READ-ONLY.

The last decision cycle's context (decision["nifty_context"]), the Insight OI levels (Kite-derived, labelled) and the
staged NIFTY ideas open today with a context label. It never approves, ranks, gates, alerts or orders anything.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter

from orchestrator import clock as clk
from orchestrator import nifty_context


def build_router(repo, idea_store, settings, market_context_service=None) -> APIRouter:
    api = APIRouter()
    if market_context_service is None:
        from orchestrator.market_context import shared   # T-966: the one process-wide cache (plan, watch, card)
        market_context_service = shared()

    @api.get("/api/orchestrator/nifty-context")
    async def nifty_context_card() -> dict[str, Any]:
        now = clk.now()   # the process clock seam (replay / sandbox time), not the wall clock
        decision = await asyncio.to_thread(repo.latest_decision)
        context = (decision or {}).get("nifty_context")
        today = now.astimezone(nifty_context.IST).date().isoformat()
        ideas: list[dict] = []
        if idea_store is not None:
            todays = await asyncio.to_thread(idea_store.ideas, session=today, events="none", limit=200)
            carried = await asyncio.to_thread(idea_store.ideas, status="ACTIVE", events="none", limit=200)
            seen: set[str] = set()
            for idea in [*todays, *carried]:
                if idea.get("idea_id") not in seen:
                    seen.add(idea.get("idea_id"))
                    ideas.append(idea)
        try:
            insight = await market_context_service.get("NIFTY")
        except Exception:   # noqa: BLE001 - information only; a failed read is shown as unavailable
            insight = {"available": False, "reason": "INSIGHT_UNREACHABLE"}
        return nifty_context.assemble(context, ideas, insight, now,
                                      stale_after_seconds=float(getattr(settings, "freshness_seconds", 60)))

    return api
