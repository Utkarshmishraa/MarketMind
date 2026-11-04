"""T-1343: GET /api/ideas/alert-review/board?weeks=1, the flaw board of the nightly alert review.

Per flaw tag: how many alerts (successor chains counted once) had it, how many could not be checked and why, and the
PAPER outcome of the tagged chains against the clear ones (paper_scores.score_cell: counts only below min_n).
PAPER / SIMULATED, decision support only: read only (no write in a GET, T-442), never an order, never a rule change.
The server computes everything; the Desk only shows it. Contract: ideas/alert_review.py ``board_view``."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query

from ideas import alert_review, day_review, tuning_decisions
from ideas.paper_ledger import PaperLedger, ledger_path
from ideas.http_perf import off_loop_json

_log = logging.getLogger(__name__)


def build_router(trading_db: "str | Path", ledger: PaperLedger | None = None) -> APIRouter:
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))
    marks = day_review.FeedbackStore(day_review.feedback_path(trading_db))   # T-1594 owner marks beside the tags

    @router.get("/api/ideas/alert-review/board")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def alert_review_board(weeks: int = Query(1, ge=1, le=12)):
        try:
            return await asyncio.to_thread(alert_review.board_view, store, weeks, feedback=marks)
        except Exception as exc:
            _log.warning("alert_review_board_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Alert review unavailable; check Operations.") from exc

    # T-1346 phase 2: OPEN alert candidates of the nightly search and the owner's append-only decisions. The POST is
    # behind the service token (install_service_token_guard, T-1190) like every write of this service.
    @router.get("/api/ideas/alert-review/candidates")
    async def alert_review_candidates():
        try:
            return await asyncio.to_thread(tuning_decisions.candidates_view, trading_db, store)
        except Exception as exc:
            _log.warning("alert_review_candidates_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Alert candidates unavailable; check Operations.") from exc

    @router.post("/api/ideas/alert-review/decisions")
    async def alert_review_decision(body: dict = Body(...)):
        try:
            saved = await asyncio.to_thread(tuning_decisions.decide, trading_db, store, body)
        except tuning_decisions.DecisionError as exc:
            raise HTTPException(exc.status, exc.problem) from exc
        except Exception as exc:
            _log.warning("alert_review_decision_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Decision could not be saved; check Operations.") from exc
        return {"ok": True, "decision": saved}

    return router
