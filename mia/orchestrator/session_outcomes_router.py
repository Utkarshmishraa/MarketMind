"""GET /api/orchestrator/session-outcomes?date= : every idea MIA triggered on a session and how it ended (T-236, R-082).
Read model only; nothing here approves, alerts or orders. Contract: orchestrator/session_outcomes.py."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date

from fastapi import APIRouter, HTTPException, Query

from orchestrator import session_outcomes

_log = logging.getLogger(__name__)


def _costs() -> dict | None:
    try:
        from replay_lab.outcomes import load_costs
        return load_costs()
    except Exception as exc:   # no cost model: rupees stay null rather than guessed
        _log.warning("session_outcomes_cost_config_unavailable error=%s", type(exc).__name__)
        return None


def build_router(store) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/session-outcomes")
    async def session_outcomes_view(date: Date | None = Query(default=None), limit: int = Query(default=500, ge=1, le=2000)):
        try:
            return await asyncio.to_thread(session_outcomes.build, store, date, _costs(), limit)
        except Exception as exc:
            _log.warning("session_outcomes_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Session outcomes unavailable; check Operations.") from exc

    return router
