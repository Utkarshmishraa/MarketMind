"""T-3103: the API of the Backtest tab 'Test a setup' (backtest.setup_runs). Owner only, twice: the front door
(front-door-routes.json private.refused, view-only writes) and here the marks only the web server sets.

    GET  /api/ideas/setup-test/form           every parameter in plain words, starting values, the change freeze
    GET  /api/ideas/setup-test/setups         the saved setups
    POST /api/ideas/setup-test/setups         save one by name
    GET  /api/ideas/setup-test/runs           the runs, newest first, with their state and top line
    POST /api/ideas/setup-test/runs           queue one run for the jobs worker (one at a time, refused in session)
    GET  /api/ideas/setup-test/runs/{id}      a finished run's result page (readable at any time)
    GET  /api/ideas/setup-test/compare?a=&b=  two saved runs side by side
    GET  /api/ideas/setup-test/chart?run=&idea=  one idea's saved chart of a run (T-3129; recorded bars, saved by the run)
    GET  /api/ideas/setup-test/named          the named setups of Research > My strategies (T-3125; saved files only)

Reads the jobs-owned run folders read-only; the POSTs write only this service's own volume. Research only: nothing here
changes an alert, approves, sizes or orders anything.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from backtest import setup_runs
from ideas import ask_contract
from ideas.http_perf import off_loop_json
from shared.observability.service_token import from_this_pc

OWNER_ONLY = "Only the owner's own browser can use Test a setup."


class RunBody(BaseModel):
    config: dict
    date_from: str
    date_to: str
    nearby: bool = False
    name: str | None = None


class SetupBody(BaseModel):
    name: str
    config: dict


def _read_mark(request: Request) -> None:
    if request.headers.get(ask_contract.OWNER_READ_HEADER) != "1":
        raise HTTPException(403, OWNER_ONLY)


def _write_mark(request: Request) -> None:
    if not from_this_pc(request.headers):
        raise HTTPException(403, OWNER_ONLY)


def _answer(call):
    try:
        return call()
    except setup_runs.SetupTestError as exc:
        detail = {"message": str(exc), "problems": exc.problems} if exc.problems else str(exc)
        raise HTTPException(exc.status, detail) from None


def build_router(clock=lambda: datetime.now(timezone.utc)) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/setup-test/form")
    def setup_test_form(request: Request):   # sync def: threadpool
        _read_mark(request)
        return setup_runs.form(clock())

    @router.get("/api/ideas/setup-test/setups")
    def setup_test_setups(request: Request):
        _read_mark(request)
        return {"setups": setup_runs.saved_setups()}

    @router.post("/api/ideas/setup-test/setups")
    def setup_test_save(request: Request, body: SetupBody):
        _write_mark(request)
        return _answer(lambda: setup_runs.save_setup(body.name, body.config, clock()))

    @router.get("/api/ideas/setup-test/runs")
    def setup_test_runs(request: Request):
        _read_mark(request)
        return {"runs": setup_runs.all_runs(clock()), "freeze": setup_runs.day_runs.freeze(clock())}

    @router.post("/api/ideas/setup-test/runs", status_code=202)
    def setup_test_start(request: Request, body: RunBody):
        _write_mark(request)
        return _answer(lambda: setup_runs.submit(body.model_dump(), clock()))

    @router.get("/api/ideas/setup-test/runs/{run_id}")
    @off_loop_json
    def setup_test_result(request: Request, run_id: str):
        _read_mark(request)
        return _answer(lambda: setup_runs.view(run_id))

    @router.get("/api/ideas/setup-test/compare")
    @off_loop_json
    def setup_test_compare(request: Request, a: str = Query(..., max_length=40), b: str = Query(..., max_length=40)):
        _read_mark(request)
        return _answer(lambda: setup_runs.compare(a, b))

    @router.get("/api/ideas/setup-test/chart")
    @off_loop_json
    def setup_test_chart(request: Request, run: str = Query(..., max_length=40), idea: str = Query(..., max_length=200)):
        _read_mark(request)
        return _answer(lambda: setup_runs.chart(run, idea))

    @router.get("/api/ideas/setup-test/named")
    @off_loop_json
    def setup_test_named(request: Request):
        _read_mark(request)
        return _answer(lambda: setup_runs.named_setups(clock()))

    return router
