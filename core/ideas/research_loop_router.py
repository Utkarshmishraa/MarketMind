"""T-2733: the research loop's read and the owner's decisions on its candidates (ideas/research_loop.py).

GET  /api/ideas/research-loop                                    last night's run, report, drift, candidates, versions
GET  /api/ideas/research-loop?only=fired                         the research rules fired last session only (Charts rail, T-4147)
POST /api/ideas/research-loop/candidates/{candidate_id}/approve  apply a CANDIDATE as a new versioned config (owner)
POST /api/ideas/research-loop/candidates/{candidate_id}/reject   record the owner's rejection (owner)
POST /api/ideas/research-loop/configs/{family}/{side}/rollback   restore the version before the one in force (owner)

Writes are behind the service token (app-wide guard, T-1190) and the web proxy's owner marker (``from_this_pc``, the
same rule as every owner write, T-1768): a viewer reads, never writes. The decision rows go to the ideas store's own
``ui_prefs`` (append only: who, when, the version replaced); the candidates are read from the paper-ledger file, which
ideas reads read-only. Nothing here places, modifies or cancels an order, approves, sizes or gates an idea.
"""
from __future__ import annotations

import asyncio
import logging
import math
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Path as PathParam, Query, Request, Response

from ideas import research_loop
from ideas.paper_ledger import PaperLedger, ledger_path

_log = logging.getLogger(__name__)
CANDIDATE_ID = r"^[0-9a-f]{16}$"


def _owner(request: Request) -> str:
    from shared.observability.service_token import VIEW_ONLY_REFUSAL, from_this_pc
    if not from_this_pc(request.headers):
        raise HTTPException(403, VIEW_ONLY_REFUSAL)
    return "owner via Tailscale" if request.headers.get("tailscale-user-login") else "owner on this PC"


def build_router(repo, trading_db: "str | Path", ledger: PaperLedger | None = None) -> APIRouter:
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))

    # T-3794 (perf capture 17-19 Nov 2026: the read 0.43-0.55 s at its median against 0.5 s, every time): the answer is
    # 4.9 MB (the research rule library's tiers per rule), built from files a night job writes, and every read built the
    # whole view again and FastAPI encoded those 4.9 MB on the event loop, where every other ideas read waited behind
    # it. The encoded answer is now kept: served as it is while the IST day, the owner's writes here (counted) and the
    # input files (research_loop.input_files) are unchanged; after a file moved it is served at once while ONE build in
    # a worker thread replaces it; after an owner write or on a new day the read waits for its own build, as before.
    from ideas import clock as clk
    from ideas.http_perf import json_body
    from ideas.read_flights import KeptAnswers, file_stamp
    kept = KeptAnswers(clk.monotonic, math.inf, math.inf, 1,
                       on_error=lambda exc: _log.warning("research_loop_view_rebuild_failed error=%s",
                                                         type(exc).__name__))
    writes = [0]   # approve / reject / roll back here: the only writers of the decision rows the view reads
    router.kept_view = kept   # the counting test reads its stats

    def encoded() -> bytes:
        return json_body(research_loop.view(repo, store)).body

    @router.get("/api/ideas/research-loop")
    async def research_loop_view(only: Annotated[str | None, Query(pattern="^fired$")] = None):
        """The whole view; ``?only=fired`` (T-4147): the research rules fired in the last session only (the Charts rail's
        list), a few KB instead of the 4.9 MB view."""
        if only == "fired":
            try:
                return await asyncio.to_thread(research_loop.fired_view)
            except Exception as exc:
                _log.warning("research_loop_fired_failed error=%s", type(exc).__name__)
                raise HTTPException(503, "Research signals unavailable; check Operations.") from exc
        try:
            soft = await asyncio.to_thread(lambda: file_stamp(*research_loop.input_files(store)))
            _how, raw = await kept.read("view", (clk.today().isoformat(), writes[0]), soft,
                                        lambda: asyncio.to_thread(encoded))
        except Exception as exc:
            _log.warning("research_loop_view_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Research loop unavailable; check Operations.") from exc
        return Response(content=raw, media_type="application/json")

    async def _act(fn, *args):
        try:
            return await asyncio.to_thread(fn, *args)
        except research_loop.Refused as exc:
            raise HTTPException(409, str(exc)) from exc
        finally:
            writes[0] += 1   # a refused write changed nothing; counting it only costs one rebuild

    @router.post("/api/ideas/research-loop/candidates/{candidate_id}/approve")
    async def approve(request: Request, candidate_id: str = PathParam(..., pattern=CANDIDATE_ID)):
        by = _owner(request)
        return {"config": await _act(research_loop.approve, repo, store, candidate_id, by),
                "live_cards": research_loop.LIVE_CARDS}

    @router.post("/api/ideas/research-loop/candidates/{candidate_id}/reject")
    async def reject(request: Request, candidate_id: str = PathParam(..., pattern=CANDIDATE_ID),
                     body: dict | None = Body(None)):
        by = _owner(request)
        return {"decision": await _act(research_loop.reject, repo, store, candidate_id, by,
                                       str((body or {}).get("reason") or ""))}

    @router.post("/api/ideas/research-loop/configs/{family}/{side}/rollback")
    async def rollback(request: Request, family: str = PathParam(..., pattern=r"^[A-Z0-9_]{1,40}$"),
                       side: str = PathParam(..., pattern=r"^[A-Z]{2,4}$")):
        by = _owner(request)
        return {"config": await _act(research_loop.rollback, repo, family, side, by),
                "live_cards": research_loop.LIVE_CARDS}

    return router
