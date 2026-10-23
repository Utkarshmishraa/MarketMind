"""T-830: GET /api/orchestrator/paper-ledger (scored cells) and GET /api/orchestrator/paper-ledger/sessions/{session}
(one session's PAPER rows). PAPER / SIMULATED, decision support only: read only (no write in a GET, T-442), never an
order, never an approval. Contracts: orchestrator/paper_scores.py and orchestrator/paper_ledger.py.
T-831: ``?kind=REPLAY`` returns the REPLAY scores / rows of candidate rule versions instead (orchestrator/paper_replay.py);
the default stays LIVE and the two are never mixed in one response. T-1588: ``?kind=HELD`` returns the held-idea
counterfactual track (orchestrator/held_track.py), its own rows and cells, never mixed with LIVE either."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException

from orchestrator import held_track, paper_scores
from orchestrator.paper_ledger import PaperLedger, ledger_path

_log = logging.getLogger(__name__)
Kind = Literal["LIVE", "REPLAY", "HELD"]   # T-1588: HELD = the held-idea counterfactual track (orchestrator/held_track.py)


def build_router(trading_db: "str | Path", ledger: PaperLedger | None = None) -> APIRouter:
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))

    @router.get("/api/orchestrator/paper-ledger")
    async def paper_ledger_scores(kind: Kind = "LIVE"):
        try:
            if kind == "REPLAY":
                return await asyncio.to_thread(paper_scores.replay_scores_view, store)
            if kind == "HELD":
                return await asyncio.to_thread(held_track.scores_view, store)
            return await asyncio.to_thread(paper_scores.scores_view, store)
        except Exception as exc:
            _log.warning("paper_ledger_scores_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper ledger unavailable; check Operations.") from exc

    @router.get("/api/orchestrator/paper-ledger/sessions/{session}")
    async def paper_ledger_session(session: Date, kind: Kind = "LIVE"):
        try:
            if kind == "REPLAY":
                return await asyncio.to_thread(paper_scores.replay_session_view, store, session.isoformat())
            if kind == "HELD":
                return await asyncio.to_thread(held_track.session_view, store, session.isoformat())
            return await asyncio.to_thread(paper_scores.session_view, store, session.isoformat())
        except Exception as exc:
            _log.warning("paper_ledger_session_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper ledger unavailable; check Operations.") from exc

    return router
