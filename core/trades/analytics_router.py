"""GET /api/trades/analytics — personal trading analytics over the Tracker's stored closed legs (T-353).

Read-only: reads the Tracker's own `personal_positions` table through `PersonalTracker.closed_trades` (the same
per-leg figures the closed-trades table shows) and each leg's recorded idea match (`personal_idea_match`, T-2512). No broker call, no server/Orchestrator call, nothing written.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from trades import analytics, idea_match
from trades.personal_trades import IST, PersonalTracker


def compute(tracker: PersonalTracker, period: str, basis: str = "net", now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    start, end = analytics.period_bounds(period, today)
    closed = tracker.closed_trades(start, end)
    with tracker.repo.connect() as conn:   # T-2512: the idea each leg came from (trades/idea_match.py)
        matches = idea_match.matches_for(conn, (i.get("id") for i in closed["items"]))
    return analytics.report(closed["items"], start, end, period, basis, now, closed.get("costs_config_version"),
                            idea_matches=matches)


def analytics_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/analytics")
    async def personal_analytics(period: str = Query(default="month", pattern="^(today|week|month|all)$"),
                                 basis: str = Query(default="net", pattern="^(net|gross)$")) -> dict[str, Any]:
        """Metrics with n, intervals and minimum samples; behaviour checks with their rule and flagged trades."""
        try:
            return await asyncio.to_thread(compute, tracker, period, basis)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
