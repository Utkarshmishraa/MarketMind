"""GET /api/orchestrator/session-outcomes?date= : every idea MIA triggered on a session and how it ended (T-236, R-082).
Read model only; nothing here approves, alerts or orders. Contract: orchestrator/session_outcomes.py."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date

from fastapi import APIRouter, HTTPException, Query

from orchestrator import session_outcomes
from orchestrator.http_perf import json_body

_log = logging.getLogger(__name__)


def _costs() -> dict | None:
    try:
        from replay_lab.outcomes import load_costs
        return load_costs()
    except Exception as exc:   # no cost model: rupees stay null rather than guessed
        _log.warning("session_outcomes_cost_config_unavailable error=%s", type(exc).__name__)
        return None


async def _positions(tracker_url: str | None) -> tuple[list[dict] | None, str | None]:
    """T-861: the Tracker's personal positions (open and closed today) for the taken-vs-not match, or (None, reason)."""
    from orchestrator.ideas import monitor
    try:
        timeout = monitor.load_monitoring()["tracker_timeout_seconds"]
    except monitor.MonitoringConfigError as exc:
        return None, f"monitoring config invalid: {exc}"
    body, reason = await monitor.tracker_positions(tracker_url, timeout)
    return (body["items"], None) if body is not None else (None, reason)


def build_router(store, tracker_url: str | None = None) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/session-outcomes")
    async def session_outcomes_view(date: Date | None = Query(default=None), limit: int = Query(default=500, ge=1, le=2000)):
        positions, reason = await _positions(tracker_url)
        try:
            # T-1515: the cost YAML, the build and the 1 MB encode all in a worker thread (they held the event loop)
            return await asyncio.to_thread(lambda: json_body(session_outcomes.build(
                store, date, _costs(), limit, positions=positions, positions_reason=reason)))
        except Exception as exc:
            _log.warning("session_outcomes_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Session outcomes unavailable; check Operations.") from exc

    return router
