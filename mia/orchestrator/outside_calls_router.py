"""T-2218: the OUTSIDE benchmark routes (contract: orchestrator/outside_calls.py). PAPER / SIMULATED, decision support
only: never an order, never an approval, never mixed into MarketMind's own paper scores or the backtest.

GET  /api/orchestrator/outside-calls?weeks=4   the pasted calls with their paper result and the comparison (read only)
POST /api/orchestrator/outside-calls/parse     what a pasted text parses to (nothing is written)
POST /api/orchestrator/outside-calls           save one confirmed call (append-only; behind the service token, T-1190)
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query

from orchestrator import outside_calls
from orchestrator.paper_ledger import PaperLedger, ledger_path

_log = logging.getLogger(__name__)


def build_router(trading_db: "str | Path", ledger: PaperLedger | None = None) -> APIRouter:
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))

    @router.get("/api/orchestrator/outside-calls")
    async def outside_calls_view(weeks: int = Query(4, ge=1, le=26)):
        try:
            return await asyncio.to_thread(outside_calls.compare_view, trading_db, store, weeks)
        except Exception as exc:
            _log.warning("outside_calls_view_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Outside calls unavailable; check Operations.") from exc

    @router.post("/api/orchestrator/outside-calls/parse")
    async def outside_calls_parse(body: dict = Body(...)):
        try:
            return outside_calls.preview(body)
        except outside_calls.CallError as exc:
            raise HTTPException(exc.status, exc.problem) from exc

    @router.post("/api/orchestrator/outside-calls")
    async def outside_calls_save(body: dict = Body(...)):
        try:
            saved = await asyncio.to_thread(outside_calls.save, trading_db, body)
        except outside_calls.CallError as exc:
            raise HTTPException(exc.status, exc.problem) from exc
        except Exception as exc:
            _log.warning("outside_call_save_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "The call could not be saved; check Operations.") from exc
        return {"ok": True, "call": saved}

    return router
