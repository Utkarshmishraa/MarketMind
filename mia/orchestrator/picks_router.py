"""GET /api/orchestrator/picks: Today's picks / breakout watch board (R-093, T-324). Read model only: the board is
evaluated on read (cached for picks.board.evaluate_seconds) and by a supervised background worker. Nothing here
approves a trade, creates an idea, sends an alert or places an order. Contract: docs/designs/T-324-picks.md."""
from __future__ import annotations

from fastapi import APIRouter


def build_router(service) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/picks")
    async def picks():
        return await service.evaluate()

    return router
