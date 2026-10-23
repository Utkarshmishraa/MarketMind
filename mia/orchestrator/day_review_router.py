"""T-1594: GET /api/orchestrator/day-review?session=YYYY-MM-DD (default: the last completed session),
POST /api/orchestrator/day-review/feedback (the owner's mark on one card; the service token guard covers every write,
T-1190) and GET /api/orchestrator/day-review/families?weeks=4 (per-family counts of the marks, data for the learning
loop). PAPER / SIMULATED outcomes, decision support only: no order, no approval, no rule change. Contract:
orchestrator/day_review.py."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query

from orchestrator import clock as clk
from orchestrator import day_review
from orchestrator.http_perf import json_body
from orchestrator.ideas.series import IST
from orchestrator.paper_ledger import PaperLedger, ledger_path

_log = logging.getLogger(__name__)


def build_router(store, trading_db: "str | Path", tracker_url: str | None = None, *,
                 ledger: PaperLedger | None = None, feedback: day_review.FeedbackStore | None = None) -> APIRouter:
    router = APIRouter()
    paper = ledger or PaperLedger(ledger_path(trading_db))
    marks = feedback or day_review.FeedbackStore(day_review.feedback_path(trading_db))

    @router.get("/api/orchestrator/day-review")
    async def day_review_view(session: Date | None = Query(default=None)):
        from orchestrator.session_outcomes_router import _costs, _positions
        positions = reason = None
        chosen = session or await asyncio.to_thread(day_review.last_completed)
        if chosen is not None and chosen == clk.now(IST).date():   # the Tracker lists today's positions only
            positions, reason = await _positions(tracker_url)
        try:
            return await asyncio.to_thread(lambda: json_body(day_review.view(
                store, paper, marks, chosen, costs_cfg=_costs(), positions=positions, positions_reason=reason)))
        except Exception as exc:
            _log.warning("day_review_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Day review unavailable; check Operations.") from exc

    @router.post("/api/orchestrator/day-review/feedback")
    async def day_review_feedback(body: dict = Body(...)):
        try:
            saved = await asyncio.to_thread(day_review.save_feedback, store, marks, body)
        except day_review.FeedbackError as exc:
            raise HTTPException(exc.status, {"problems": exc.problems}) from exc
        except Exception as exc:
            _log.warning("day_review_feedback_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Day review feedback could not be saved; check Operations.") from exc
        return {"ok": True, "feedback": saved}

    @router.get("/api/orchestrator/day-review/families")
    async def day_review_families(weeks: int = Query(4, ge=1, le=52)):
        try:
            return await asyncio.to_thread(day_review.families_view, marks, weeks)
        except Exception as exc:
            _log.warning("day_review_families_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Day review counts unavailable; check Operations.") from exc

    return router
