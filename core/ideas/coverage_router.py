"""GET /api/ideas/coverage-matrix (T-3721, owner and tester at the front door): Research > Coverage, the market-condition x idea-kind
matrix of what the live ideas store alerted over the sessions it recorded, with which empty or thin cells could be calibrated now.
It serves the newest file of the after-close step ``coverage`` (shared.contracts.night_results; backtest.tools.research_night) or,
with none, what is missing, which job fills it, when it last ran and when it runs next. RESEARCH / READ-ONLY counts: a gap is a fact
about what alerted, never a claim that a rule would be right there; no alert, gate, size or approval reads it."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable

from fastapi import APIRouter

from shared.contracts import night_results

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

ROUTE = "/api/ideas/coverage-matrix"
JOB = "coverage"
FILLS = ("The coverage job counts, after each session's close, which idea kinds alerted under each market condition "
         "(stored files only; no Kite call, nothing fetched from the web).")


def view(stored: dict | None, status: dict) -> dict:
    """The route's answer from the stored result (None = none yet) and the job's status."""
    base = {"job": {**status, "name": "Coverage job"}, "fills": FILLS}
    if not stored or not stored.get("matrix"):
        return {**base, "state": "EMPTY", "label": "RESEARCH / READ-ONLY", "matrix": {},
                "reason": "No coverage matrix is stored yet: its job has not run on this machine."}
    return {**base, "state": "OK", **{k: stored.get(k) for k in ("label", "built_at", "first_recorded_session", "recorded_sessions",
                                                                    "min_sessions", "conditions", "kinds", "matrix", "calibratable",
                                                                    "history_sessions", "basis")}}


def build_router(read: Callable[[], dict | None] | None = None, now: Callable[[], datetime] | None = None,
                 status_of: Callable[[str, datetime], dict] | None = None) -> APIRouter:
    router = APIRouter()

    @router.get(ROUTE)
    def coverage_matrix() -> dict:
        from ideas import clock as clk
        from ideas.research_job_status import job_status
        status = (status_of or job_status)(JOB, (now or clk.now)())
        try:
            return view((read or (lambda: night_results.read(night_results.COVERAGE)))(), status)
        except Exception as exc:  # noqa: BLE001 - display read: unreadable is said, never an empty matrix
            log.warning("coverage_matrix_unreadable error=%s", type(exc).__name__)
            return {"state": "UNAVAILABLE", "label": "RESEARCH / READ-ONLY", "matrix": {}, "job": {**status, "name": "Coverage job"}, "fills": FILLS,
                    "reason": "The stored coverage matrix could not be read now."}
    return router
