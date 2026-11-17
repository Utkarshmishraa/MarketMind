"""T-3801: when an after-close job last ran and when it runs next, for a Research tab's honest empty state ("which job
fills this, when it last ran, when it runs next"). Reads only the jobs container's scheduler view and batch state
(shared.contracts.scheduler_view, the one contract between jobs and ideas); never imports the jobs package.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable

from shared.contracts import scheduler_view

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


def _ist():
    from ideas.clock import IST
    return IST


def next_chain_start(view, now: datetime, ran_on: str | None) -> datetime | None:
    """The first after-close chain start after ``now`` on a day the calendar says is a session (a day whose job already
    succeeded is skipped); None when the view's window holds none."""
    ist = _ist()
    today = now.astimezone(ist).date()
    for day in sorted(d for d in view.days if d >= today):
        if view.day_state(day) is not True or day.isoformat() == ran_on:
            continue
        hold = view.hold(day)
        if not hold or hold[1] is None:
            continue
        at = datetime.combine(day, hold[1], ist)
        if at > now:
            return at
    return None


def job_status(job: str, now: datetime, *, read_view: Callable = scheduler_view.read,
               load_state: Callable = scheduler_view.load_state) -> dict:
    """{"job", "last_session", "last_status", "last_finished_at", "last_result", "next_run_at"}: the job's newest
    recorded session (None when it never ran on this machine) and its next chain start (None when unknown)."""
    out = {"job": job, "last_session": None, "last_status": None, "last_finished_at": None, "last_result": None,
           "next_run_at": None}
    try:
        view = read_view(now)
    except scheduler_view.SchedulerViewError as exc:
        _log.info("research_job_status_view_unread job=%s code=%s", job, exc.code)
        view = None
    try:
        state_file = view.state_file if view is not None else scheduler_view.state_path()
        sessions = (load_state(state_file).get("jobs") or {}).get(job) or {}
    except (OSError, ValueError, scheduler_view.SchedulerViewError):
        sessions = {}
    if sessions:
        last = max(sessions)
        rec = sessions[last] if isinstance(sessions[last], dict) else {}
        out.update(last_session=last, last_status=rec.get("status"), last_finished_at=rec.get("finished_at"),
                   last_result=rec.get("result") or rec.get("reason"))
    if view is not None:
        ran = out["last_session"] if out["last_status"] == "SUCCESS" else None
        at = next_chain_start(view, now, ran)
        out["next_run_at"] = at.isoformat(timespec="minutes") if at else None
    return out
