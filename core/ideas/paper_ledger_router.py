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
import math
from datetime import date as Date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from ideas import held_track, paper_capital, paper_scores, performance
from ideas.paper_ledger import PaperLedger, ledger_path
from ideas.http_perf import off_loop_json

_log = logging.getLogger(__name__)
Kind = Literal["LIVE", "REPLAY", "HELD"]   # T-1588: HELD = the held-idea counterfactual track (ideas/held_track.py)


def build_router(trading_db: "str | Path", ledger: PaperLedger | None = None) -> APIRouter:
    router = APIRouter()
    store = ledger or PaperLedger(ledger_path(trading_db))

    # T-2740 (in-app timing 3-5 Nov: 510-874 ms against 500 ms): every read scored every cell again; the scored body is
    # kept per kind and IST day (the `recent` window counts back from today). T-3222 (in-app timing 7 Nov 15:52: 2.5 s,
    # 11 Nov: browser p95 2.9 s while p50 5 ms): the body was dropped as soon as the ledger file or its write-ahead log
    # moved, and the ledger database is written all day (the option lane's log rows, the review and research tracks beside
    # the nightly paper_ledger job), so the next read waited for a full scoring (~2.5 s on the grown ledger). Now a moved
    # file (soft version) serves the kept body at once while ONE background scoring replaces it; a new IST day (hard)
    # still waits. An UNAVAILABLE body is never kept (a ledger that appears later is read at once).
    from ideas import clock as clk
    from ideas.read_flights import KeptAnswers, file_stamp

    kept = KeptAnswers(clk.monotonic, math.inf, math.inf, 6,
                       on_error=lambda exc: _log.warning("paper_ledger_scores_refresh_failed error=%s",
                                                         type(exc).__name__),
                       keepable=lambda body: isinstance(body, dict) and body.get("status") == "OK")
    async def kept_read(query, build):
        """The kept body of ``query`` (``build`` runs in a worker thread): served at once on a moved ledger file while
        ONE background build replaces it; a new IST day waits."""
        path = store.database_path
        soft = await asyncio.to_thread(file_stamp, path, path.with_name(path.name + "-wal"), held_track.RULE_FILE,
                                  paper_capital.CONFIG_FILE)
        _how, body = await kept.read(query, clk.today().isoformat(), soft, lambda: asyncio.to_thread(build))
        return body

    async def kept_scores(kind: str):
        view = {"REPLAY": paper_scores.replay_scores_view, "HELD": held_track.scores_view}.get(kind,
                                                                                            paper_scores.scores_view)
        return await kept_read(kind, lambda: view(store))

    # T-3314 (slow list 11 Nov: GET /api/ideas/performance p95 2.6 s, p50 935 ms): the matrix kept its body only while
    # the ledger file AND its write-ahead log were unchanged (a second keep in performance.py), and the ledger is written
    # all day (T-3222 above), so nearly every read scored every outcome record again. It now reads through the same kept
    # answers as the scores (its own query); that second keep is deleted.
    async def kept_matrix():
        return await kept_read("performance", lambda: performance.performance_view(store))
    router.kept_scores, router.read_scores = kept, kept_scores   # the counting tests read through these
    router.read_matrix = kept_matrix

    @router.get("/api/ideas/paper-ledger")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def paper_ledger_scores(kind: Kind = "LIVE"):
        try:
            return await kept_scores(kind)
        except Exception as exc:
            _log.warning("paper_ledger_scores_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper ledger unavailable; check Operations.") from exc

    # Owner 19 Nov 2026: what the stored paper ledger would have made on 1-5 lakh (ideas/paper_capital.py), read only on the
    # same ledger file; kept per capital like the scores (a moved ledger serves the kept body while one build replaces it)
    @router.get("/api/ideas/paper-capital")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def paper_capital_replay(capital: float | None = Query(None, ge=10_000, le=100_000_000)):
        try:
            return await kept_read(f"capital:{capital}", lambda: paper_capital.view(store, capital))
        except Exception as exc:
            _log.warning("paper_capital_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Paper capital replay unavailable; check Operations.") from exc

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
            return await kept_matrix()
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
