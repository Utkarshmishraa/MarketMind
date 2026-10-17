"""T-830: GET /api/orchestrator/paper-ledger (scored cells) and GET /api/orchestrator/paper-ledger/sessions/{session}
(one session's PAPER rows). PAPER / SIMULATED, decision support only: read only (no write in a GET, T-442), never an
order, never an approval. Contracts: orchestrator/paper_scores.py and orchestrator/paper_ledger.py."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date
from pathlib import Path

from fastapi import APIRouter, HTTPException

from orchestrator import paper_scores
from orchestrator.paper_ledger import PaperLedger, ledger_path

_log = logging.getLogger(__name__)


def build_router(trading_db: "str | Path", ledger: PaperLedger | None = None) -> APIRouter:
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))

    @router.get("/api/orchestrator/paper-ledger")
    async def paper_ledger_scores():
        try:
            return await asyncio.to_thread(paper_scores.scores_view, store)
        except Exception as exc:
            _log.warning("paper_ledger_scores_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper ledger unavailable; check Operations.") from exc

    @router.get("/api/orchestrator/paper-ledger/sessions/{session}")
    async def paper_ledger_session(session: Date):
        try:
            return await asyncio.to_thread(paper_scores.session_view, store, session.isoformat())
        except Exception as exc:
            _log.warning("paper_ledger_session_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper ledger unavailable; check Operations.") from exc

    return router
