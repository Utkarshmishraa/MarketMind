"""T-830: GET /api/ideas/paper-ledger (scored cells) and GET /api/ideas/paper-ledger/sessions/{session}
(one session's PAPER rows). PAPER / SIMULATED, decision support only: read only (no write in a GET, T-442), never an
order, never an approval. Contracts: ideas/paper_scores.py and ideas/paper_ledger.py.
T-831: ``?kind=REPLAY`` returns the REPLAY scores / rows of candidate rule versions instead (ideas/paper_replay.py);
the default stays LIVE and the two are never mixed in one response. T-1588: ``?kind=HELD`` returns the held-idea
counterfactual track (ideas/held_track.py), its own rows and cells, never mixed with LIVE either.
T-2642: GET /api/ideas/performance (the matrix), /performance/records (the outcome records behind a row) and
/performance/summary (the daily / weekly research summary), read only on the same ledger file."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from ideas import held_track, paper_scores, performance
from ideas.paper_ledger import PaperLedger, ledger_path
from ideas.http_perf import off_loop_json

_log = logging.getLogger(__name__)
Kind = Literal["LIVE", "REPLAY", "HELD"]   # T-1588: HELD = the held-idea counterfactual track (ideas/held_track.py)


def build_router(trading_db: "str | Path", ledger: PaperLedger | None = None) -> APIRouter:
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))

    def kept_scores(kind: str):
        """T-2740 (in-app timing 3-5 Nov: 510-874 ms against 500 ms; 310 ms alone off-market): every read loaded every
        ledger row and scored every cell again, although the ledger file is written only by the nightly paper_ledger
        job (and the replay / held tracks beside it). The scored body is kept per kind and IST day (the `recent` window
        counts back from today) until the ledger file, its write-ahead log or the HELD track's promotion rule file
        changes (config_cache.memo_by_stat; validation.yaml's reporting block is read once per process already)."""
        from config_cache import memo_by_stat
        from ideas import clock as clk
        view = {"REPLAY": paper_scores.replay_scores_view, "HELD": held_track.scores_view}.get(kind,
                                                                                            paper_scores.scores_view)
        path = store.database_path
        return memo_by_stat(("paper_ledger_scores", str(path), kind, clk.today().isoformat()),
                            [path, path.with_name(path.name + "-wal"), held_track.RULE_FILE], lambda: view(store))

    @router.get("/api/ideas/paper-ledger")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def paper_ledger_scores(kind: Kind = "LIVE"):
        try:
            return await asyncio.to_thread(kept_scores, kind)
        except Exception as exc:
            _log.warning("paper_ledger_scores_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper ledger unavailable; check Operations.") from exc

    @router.get("/api/ideas/paper-ledger/sessions/{session}")
    @off_loop_json   # T-2677: the body is encoded off the event loop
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

    # T-2642: the performance matrix, the outcome records behind a row and the research summary (ideas/performance.py,
    # ideas/outcome_records.py), read only on the same ledger file
    @router.get("/api/ideas/performance")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def performance_matrix():
        try:
            return await asyncio.to_thread(performance.performance_view, store)
        except Exception as exc:
            _log.warning("performance_matrix_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Performance matrix unavailable; check Operations.") from exc

    @router.get("/api/ideas/performance/records")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def performance_records(family: str | None = None, side: str | None = None, kind: str | None = None,
                                  confirmation: str | None = None, result: Literal["passed", "failed", "neither"] | None = None,
                                  regime: str | None = None, provenance: str | None = None, state: str | None = None,
                                  session: Date | None = None, limit: int = Query(200, ge=1, le=1000)):
        try:
            return await asyncio.to_thread(performance.records_view, store, family=family, side=side, kind=kind,
                                           confirmation=confirmation, result=result, regime=regime,
                                           provenance=provenance, state=state,
                                           session=session.isoformat() if session else None, limit=limit)
        except Exception as exc:
            _log.warning("performance_records_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Outcome records unavailable; check Operations.") from exc

    # T-2642 Part 8: every idea type's lifecycle stage (ideas/ideas/type_lifecycle.py), read only
    @router.get("/api/ideas/idea-types/stages")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def idea_type_stages():
        from ideas.backtest_summary import kept_page_summary
        from ideas.ideas import type_lifecycle
        try:
            # owner 5 Nov: the Backtest page's one kept answer (never a rebuild while the read waits on a store write)
            try:
                summary = await kept_page_summary()
            except Exception:  # noqa: BLE001 - unreadable backtest: stated in every row (type_lifecycle.view)
                summary = None
            return await asyncio.to_thread(type_lifecycle.view, trading_db, lambda: summary)
        except Exception as exc:
            _log.warning("idea_type_stages_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Idea type stages unavailable; check Operations.") from exc

    @router.get("/api/ideas/performance/summary")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def performance_summary(kind: Literal["daily", "weekly"] = "daily",
                                  period: str | None = Query(None, pattern=r"^\d{4}-(\d{2}-\d{2}|W\d{2})$")):
        try:
            return await asyncio.to_thread(performance.summary_view, store, kind, period)
        except Exception as exc:
            _log.warning("performance_summary_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Research summary unavailable; check Operations.") from exc

    return router
