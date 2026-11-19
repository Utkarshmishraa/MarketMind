"""T-1594: GET /api/ideas/day-review?session=YYYY-MM-DD (default: the last completed session),
POST /api/ideas/day-review/feedback (the owner's mark on one card; the service token guard covers every write,
T-1190) and GET /api/ideas/day-review/families?weeks=4 (per-family counts of the marks, data for the learning
loop). PAPER / SIMULATED outcomes, decision support only: no order, no approval, no rule change. Contract:
ideas/day_review.py."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

from ideas import clock as clk
from ideas import ask_contract, day_review, day_table
from ideas.http_perf import json_body
from shared.session import IST
from ideas.paper_ledger import PaperLedger, ledger_path
from ideas.read_flights import ReadFlights

_log = logging.getLogger(__name__)


def build_router(store, trading_db: "str | Path", tracker_url: str | None = None, *,
                 ledger: PaperLedger | None = None, feedback: day_review.FeedbackStore | None = None) -> APIRouter:
    router = APIRouter()
    paper = ledger or PaperLedger(ledger_path(trading_db))
    marks = feedback or day_review.FeedbackStore(day_review.feedback_path(trading_db))
    flights = ReadFlights()   # T-2891: concurrent first reads of one past session share one build
    filling = asyncio.Lock()  # T-2891: at most one fill of earlier sessions at a time
    tasks: set[asyncio.Task] = set()

    async def fill_earlier(latest: Date, costs_cfg) -> None:
        """After the default read (the start-up warm, the page's first open): the earlier sessions' bodies, off the event
        loop, so the Previous button is one file. A failure costs a later read a build, never this read's answer."""
        if filling.locked():
            return
        async with filling:
            try:
                await asyncio.to_thread(day_review.fill_kept, store, paper, marks, latest, costs_cfg=costs_cfg)
            except Exception as exc:
                _log.warning("day_review_fill_failed error=%s", type(exc).__name__)

    async def refresh(chosen: Date, fresh) -> None:
        """The fresh body of a session whose kept body was just served stale (one build per session at a time)."""
        try:
            await flights.run(("fresh", chosen), fresh)
        except Exception as exc:
            _log.warning("day_review_refresh_failed error=%s", type(exc).__name__)

    @router.get("/api/ideas/day-review")
    async def day_review_view(session: Date | None = Query(default=None)):
        from ideas.session_outcomes_inputs import outcome_costs as _costs, outcome_positions as _positions
        positions = reason = None
        chosen = session or await asyncio.to_thread(day_review.last_completed)
        if chosen is not None and chosen == clk.now(IST).date():   # the Tracker lists today's positions only
            positions, reason = await _positions(tracker_url)

        def body(stale_ok: bool):
            built = day_review.view(store, paper, marks, chosen, costs_cfg=_costs(), positions=positions,
                                    positions_reason=reason, stale_ok=stale_ok)
            return bool((built.get("kept") or {}).get("stale")), json_body(built)

        async def build():
            return await asyncio.to_thread(body, True)
        try:
            stale, answer = await (build() if positions is not None or reason is not None else flights.run(chosen, build))
            if stale:   # DB audit 17 Nov 2026: the kept body was served, labelled; the fresh one is built behind it
                task = asyncio.create_task(refresh(chosen, lambda: asyncio.to_thread(body, False)))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            if session is None and chosen is not None:
                task = asyncio.create_task(fill_earlier(chosen, _costs()))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            return answer
        except Exception as exc:
            _log.warning("day_review_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Day review unavailable; check Operations.") from exc

    async def day_table_of(request: Request, session: Date | None) -> dict:
        """The day table of a session (default: the last completed one), owner only: every idea of the day, alerted or not, with
        what happened to it. A finished session's table is stored for the research code (FeedbackStore.keep_table)."""
        if request.headers.get(ask_contract.OWNER_READ_HEADER) != "1":
            raise HTTPException(403, "Only the owner's own browser can see this.")
        from ideas.ideas.option_lane import record
        from ideas.session_outcomes_inputs import outcome_costs as _costs, outcome_positions as _positions
        chosen = session or await asyncio.to_thread(day_review.last_completed)
        positions = reason = None
        if chosen is not None and chosen == clk.now(IST).date():
            positions, reason = await _positions(tracker_url)

        def build() -> dict:
            view = day_review.view(store, paper, marks, chosen, costs_cfg=_costs(), positions=positions,
                                   positions_reason=reason, stale_ok=True)
            if view.get("status") != "OK":
                return {"status": "UNAVAILABLE", "reason": view.get("reason") or "no completed session found"}
            iso = view["session"]
            try:
                lane, lane_note = record.session_setups(store, iso), None
            except Exception as exc:   # noqa: BLE001 - the ideas still show; the lane's missed and refused rows say they are not read
                _log.warning("day_table_lane_unreadable error=%s", type(exc).__name__)
                lane, lane_note = [], "the options lane's decisions of this session could not be read: its missed and refused rows are not listed"
            table = day_table.build(iso, view["cards"], lane)
            table.update(status="OK", period_state=view.get("period_state"), previous_session=view.get("previous_session"),
                         later_session=view.get("later_session"), outcome_basis=view.get("outcome_basis"),
                         ledger_built_at=view.get("ledger_built_at"), note=lane_note, as_of=view.get("as_of"))
            if view.get("period_state") == "HISTORY":   # a finished session: its table is stored for the research code
                marks.keep_table(iso, table)
            return table
        built = await asyncio.to_thread(build)
        if built.get("status") != "OK":
            raise HTTPException(503, built.get("reason") or "Day table unavailable; check Operations.")
        return built

    @router.get("/api/ideas/day-review/table")
    async def day_review_table(request: Request, session: Date | None = Query(default=None), kind: str | None = Query(default=None),
                               rule: str | None = Query(default=None), verdict: str | None = Query(default=None)):
        table = await day_table_of(request, session)
        return json_body(day_table.filtered(table, kind=kind, rule=rule, verdict=verdict)) \
            if kind or rule or verdict else json_body(table)

    @router.get("/api/ideas/day-review/table.csv")
    async def day_review_table_csv(request: Request, session: Date | None = Query(default=None), kind: str | None = Query(default=None),
                                   rule: str | None = Query(default=None), verdict: str | None = Query(default=None)):
        table = day_table.filtered(await day_table_of(request, session), kind=kind, rule=rule, verdict=verdict)
        return Response(day_table.csv_text(table), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="day-ideas-{table["session"]}.csv"'})

    @router.post("/api/ideas/day-review/feedback")
    async def day_review_feedback(body: dict = Body(...)):
        try:
            saved = await asyncio.to_thread(day_review.save_feedback, store, marks, body)
        except day_review.FeedbackError as exc:
            raise HTTPException(exc.status, {"problems": exc.problems}) from exc
        except Exception as exc:
            _log.warning("day_review_feedback_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Day review feedback could not be saved; check Operations.") from exc
        return {"ok": True, "feedback": saved}

    return router
