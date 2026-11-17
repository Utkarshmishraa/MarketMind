"""GET /api/ideas/jump-risk (T-3801, owner only at the front door): the newest stored jump-risk run, ranked by the share
of movement that came from jumps (largest first; names with not enough day bars last), or, with no stored run, what is
missing, which job fills it, when it last ran and when it runs next. Reads the jobs-state store read-only.
Information only: no alert, gate, size or approval reads it."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable

from ideas.jump_risk.store import JumpRiskStore

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

ROUTE = "/api/ideas/jump-risk"
JOB = "jump_risk"
LABEL = "INFORMATION ONLY"
FILLS = ("The jump-risk job measures every index and F&O stock from the stored day bars after each session's close "
         "(no Kite call, nothing fetched from the web).")


def rank_key(row: dict) -> tuple:
    m = row.get("measured") or {}
    share = m.get("jump_share_pct")
    return (m.get("state") != "OK" or share is None, -(share or 0.0), -abs(m.get("worst_gap_pct") or 0.0), row["symbol"])


def view(stored: dict | None, status: dict, *, exists: bool) -> dict:
    """The answer of the route from the stored run (None = none) and the job's status."""
    base = {"label": LABEL, "job": {**status, "name": "Jump-risk job"}, "fills": FILLS}
    if stored is None or not stored.get("rows"):
        missing = ("No jump-risk run is stored yet." if exists else
                   "The jump-risk store does not exist yet: its job has not run on this machine.")
        return {**base, "state": "EMPTY", "reason": missing, "rows": []}
    rows = sorted(stored["rows"], key=rank_key)
    return {**base, "state": "OK", "run": stored["run"], "rows": rows}


def read(store: JumpRiskStore, status: dict) -> dict:
    if not store.exists():
        return view(None, status, exists=False)
    return view(store.latest(), status, exists=True)


def build_router(store_factory: Callable[[], JumpRiskStore] | None = None, now: Callable[[], datetime] | None = None,
                 status_of: Callable[[str, datetime], dict] | None = None):
    from fastapi import APIRouter
    router = APIRouter()

    @router.get(ROUTE)
    def jump_risk() -> dict:
        from ideas import clock as clk
        from ideas.research_job_status import job_status
        at = (now or clk.now)()
        status = (status_of or job_status)(JOB, at)
        try:
            return read((store_factory or (lambda: JumpRiskStore(read_only=True)))(), status)
        except Exception as exc:  # noqa: BLE001 - display read: unreadable is said, never an empty table
            _log.warning("jump_risk_unreadable error=%s", type(exc).__name__)
            return {"label": LABEL, "state": "UNAVAILABLE", "job": {**status, "name": "Jump-risk job"}, "fills": FILLS, "rows": [],
                    "reason": f"the stored jump-risk run could not be read ({type(exc).__name__})"}
    return router
