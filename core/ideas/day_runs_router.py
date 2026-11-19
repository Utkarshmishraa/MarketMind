"""T-1392 (Test a day 7/8): the TEST API of the one Test-a-day runner (backtest.sandbox.day_runs).

    GET  /api/ideas/test-day/runs                 the runs (newest first), the recorded days, the change freeze
    POST /api/ideas/test-day/runs  {session}      queue one run for the jobs worker (one at a time)
    GET  /api/ideas/test-day/runs/{id}/report     the run's report (report.json of backtest.sandbox.report)
    GET  /api/ideas/test-day/runs/{id}/desk?at=   the run's approval queue at a simulated instant (Desk TEST slider)

Read-only over the run folders (the jobs-owned volume, read-only here); the POST writes only one request file in this
service's own volume. Every answer is labelled TEST / SIMULATED. T-3955: the record of past runs (the list and a run's
report, the Research page's own cards) is a plain read and answers in the session too; while TEST data is off (the
market session is live: ideas.test_mode, the one gate) starting a run and the Desk view of a run's ideas are refused
with 403, and the POST is also refused inside the change freeze (423).
Decision support only: nothing here approves, sizes or orders anything.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from ideas import test_mode
from backtest.sandbox import day_runs
from ideas.http_perf import off_loop_json


class StartBody(BaseModel):
    session: str


def _gate() -> dict:
    gate = test_mode.status()
    if not gate["available"]:
        raise HTTPException(403, f"Test a day unavailable: {gate['reason']}. {gate.get('disabled_reason') or ''}".strip())
    return gate


def _answer(call):
    try:
        return call()
    except day_runs.TestDayError as exc:
        raise HTTPException(exc.status, str(exc)) from None


def build_router(clock=lambda: datetime.now(timezone.utc)) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/test-day/runs")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    def test_day_runs():   # sync def: threadpool (file reads); T-3955: no TEST gate, a read of the record
        runs = day_runs.all_runs()
        for run in runs:
            if run.get("state") == day_runs.DONE:
                run["summary"] = day_runs.summary(run["run_id"])
        days = day_runs.recorded_days()
        return {"label": day_runs.LABEL, "test": True, "configured": day_runs.requests_dir() is not None,
                "runs": runs, "days": days, "daily": day_runs.days_view(days, runs), "freeze": day_runs.freeze(clock())}

    @router.post("/api/ideas/test-day/runs", status_code=202)
    def test_day_start(body: StartBody):
        _gate()
        return _answer(lambda: day_runs.submit(body.session, clock()))

    @router.get("/api/ideas/test-day/runs/{run_id}/report")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    def test_day_report(run_id: str):   # T-3955: no TEST gate, a read of the record
        return _answer(lambda: day_runs.report(run_id))

    @router.get("/api/ideas/test-day/runs/{run_id}/desk")
    @off_loop_json   # T-2677: the body is encoded off the event loop
    def test_day_desk(run_id: str, at: str = Query(..., description="a simulated instant, ISO with offset")):
        _gate()
        try:
            when = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(422, "at must be an ISO time with its offset") from None
        if when.tzinfo is None:
            raise HTTPException(422, "at must carry its offset (e.g. +05:30)")
        return _answer(lambda: day_runs.desk_at(run_id, when))

    return router
