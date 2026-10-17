"""GET /api/orchestrator/picks: Today's picks / breakout watch board (R-093, T-324). Read model only (T-948): the
supervised background worker evaluates and saves the board; a read serves the worker's latest board, or the same
evaluation of a copy saved nowhere (cached for picks.board.evaluate_seconds). Nothing here
approves a trade, creates an idea, sends an alert or places an order. Contract: docs/designs/T-324-picks.md."""
from __future__ import annotations

from fastapi import APIRouter


def build_router(service) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/picks")
    async def picks():
        return await service.view()   # T-948: never saves the board

    return router
