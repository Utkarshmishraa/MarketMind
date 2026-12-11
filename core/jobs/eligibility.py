"""The one answer to "which (job, session) records may a batch pass run now?" (owner incident brief 10 Nov 2026, P0).

Before: the scheduler loop (jobs.loop.earliest_retry) woke for the earliest ``next_attempt_at`` of ANY failed record
that was not stopped, while the Runner (jobs.runner.Runner.plan) ran only the records its catch-up rule selects. Live
state 11 Nov: backtest_stale_rebuild, session 2026-11-08, FAILED with next_attempt_at 2026-11-09T04:22Z, ``catch_up:
latest``, max_retries 0, and the 9 Nov session already a SUCCESS. The Runner would never run that record again (a
latest-policy job runs only its newest due session), but every loop start (its retry memory reset on each restart)
started one batch pass for it: a pass with nothing to do, beside the live stack.

Both now ask this module. It is read-only: it never writes the state file, never runs anything.

- ``runnable(record, now, latest_due)``: may a pass run the job for that session now (T-930 / T-1746 rules).
- ``Planner.plan``: the (job, session) pairs a pass runs, ``catch_up: latest`` only the newest due session,
  ``catch_up: each`` every due session not yet SUCCEEDED, oldest first then config order.
- ``Planner.explain``: the same plan plus every candidate record it skipped, with the reason (observability).
- ``Planner.retry_wake``: the earliest back-off retry (``next_attempt_at``) of a record the plan would select at that
  time: a candidate session (the latest due one, or any due one for ``each``), FAILED / TIMEOUT, not stopped, its
  login window (``retry_until``) not over, or (T-3407) DEFERRED while a backtest run filled the memory (HEAVY_BUSY).
  None when no such timer exists.
- ``Planner.login_waiting``: the candidate records waiting for a Kite login (LOGIN_NEEDED inside ``retry_until``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from jobs import retry_policy
from jobs.chain import SUMMARY_JOB
from jobs.jobs import IST, ExchangeCalendar, Job, Settings

SUCCESS, FAILED, TIMEOUT = "SUCCESS", "FAILED", "TIMEOUT"
RETRYABLE = (FAILED, TIMEOUT)
DEFERRED = "DEFERRED"


def waits_on_timer(record) -> bool:
    """A record a later pass runs at its ``next_attempt_at``: a failed round that is not stopped, or (T-3407) a job
    DEFERRED because a backtest run filled the container's memory (HEAVY_BUSY): the loop wakes for it the same night."""
    if not isinstance(record, dict):
        return False
    if record.get("status") == DEFERRED:
        return record.get("failure_class") == retry_policy.HEAVY_BUSY
    return record.get("status") in RETRYABLE and not record.get("stopped")


def _when(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text)) if text else None
    except ValueError:
        return None


def login_window_over(record: dict, now: datetime) -> bool:
    """A LOGIN_NEEDED record whose window (``retry_until``) has ended."""
    if record.get("failure_class") != retry_policy.LOGIN_NEEDED:
        return False
    until = _when(record.get("retry_until"))
    return until is not None and now >= until


def runnable(record: dict | None, now: datetime, latest_due: date | None) -> bool:
    """T-930: may this pass run the job for this session? SUCCESS never; a stopped failed round (or a login window that
    is over) only once a newer session is due; a failed round waiting for its back-off not before next_attempt_at;
    everything else yes."""
    record = record if isinstance(record, dict) else {}
    status = record.get("status")
    if status == SUCCESS:
        return False
    if status not in RETRYABLE:
        return True
    if retry_policy.gave_up(record):
        return False
    if record.get("stopped") or login_window_over(record, now):
        started = record.get("round_session")
        return bool(started and latest_due and latest_due.isoformat() > str(started))
    retry_at = record.get("next_attempt_at")
    if retry_at:
        at = _when(retry_at)
        return True if at is None else now >= at
    return True   # a failure recorded before T-930: one more pass, which starts a capped round


def skip_reason(record: dict | None, now: datetime, latest_due: date | None) -> str:
    """Plain words for why ``runnable`` said no (observability only)."""
    record = record if isinstance(record, dict) else {}
    if record.get("status") == SUCCESS:
        return "already succeeded"
    if retry_policy.gave_up(record):
        return "gave up on this session: only --force-session runs it again"
    if record.get("stopped"):
        return "retry round stopped: waits for a newer session"
    if login_window_over(record, now):
        return "Kite-login window over: waits for a newer session"
    return f"back-off: not before {record.get('next_attempt_at')}"


def summary_outdated(state: dict, session_key: str) -> bool:
    """T-2098: the chain summary of ``session_key`` was written before another job of that session finished (a
    back-off pass ran a failed job again, or a deferred one ran): it is out of date, so the next plan runs it again and
    the night rest reads the new result."""
    record = ((state.get("jobs") or {}).get(SUMMARY_JOB) or {}).get(session_key) or {}
    if record.get("status") != SUCCESS:
        return False
    try:
        written = datetime.fromisoformat(record["finished_at"])
        later = [datetime.fromisoformat(sessions[session_key]["finished_at"])
                 for name, sessions in state["jobs"].items()
                 if name != SUMMARY_JOB and isinstance(sessions, dict)
                 and (sessions.get(session_key) or {}).get("finished_at")]
    except (KeyError, TypeError, ValueError):
        return True   # unreadable times: write the summary again rather than trust an old one
    return any(at > written for at in later)


@dataclass(frozen=True)
class RetryWake:
    """One back-off retry the loop may wake for: when, and which (job, session) record it belongs to. ``key`` changes
    whenever the record's retry time changes, so a re-armed retry is a new wake (restart-safe dedup, jobs.loop)."""
    at: datetime
    job: str
    session: str

    @property
    def key(self) -> str:
        return f"{self.job}|{self.session}|{self.at.isoformat()}"


class Planner:
    """The read-only planning both the Runner and the scheduler loop use (one rule, no copy)."""

    def __init__(self, settings: Settings, calendar: ExchangeCalendar | None = None):
        self.settings = settings
        self.calendar = calendar or ExchangeCalendar(settings.calendar_file)

    def due_sessions(self, job: Job, now: datetime) -> list[date]:
        today = now.astimezone(IST).date()
        days = self.calendar.recent_days(today, self.settings.recovery_sessions, job.trading_days_only)
        return [d for d in days if job.due_at(d, self.settings.close_on(d)) <= now]   # T-360: per-session close

    def candidates(self, job: Job, now: datetime, state: dict) -> tuple[list[tuple[date, dict | None]], date | None]:
        """The sessions the catch-up rule looks at (latest: the newest due one; each: every due one) with their
        records, and the newest due session."""
        due = self.due_sessions(job, now)
        jobs = state.get("jobs") if isinstance(state, dict) else None
        done = (jobs or {}).get(job.name) if isinstance(jobs, dict) else None
        done = done if isinstance(done, dict) else {}
        if job.name == SUMMARY_JOB:   # T-2098: a job of the session ran after the summary: write it again
            done = {key: (None if summary_outdated(state, key) else record) for key, record in done.items()}
        latest = due[-1] if due else None
        sessions = ([latest] if latest else []) if job.catch_up == "latest" else due
        return [(d, done.get(d.isoformat())) for d in sessions], latest

    def explain(self, now: datetime, state: dict, only: set[str] | None = None) -> dict:
        """{"selected": [(job, session)], "skipped": [{"job", "session", "why"}]}: the plan, and each candidate record
        it left out (a SUCCESS is not listed: that is the normal day)."""
        work: list[tuple[Job, date]] = []
        backlog: set[tuple[str, date]] = set()
        skipped: list[dict] = []
        for job in self.settings.jobs:
            if only and job.name not in only:
                continue
            pairs, latest = self.candidates(job, now, state)
            for session, record in pairs:
                if runnable(record, now, latest):
                    work.append((job, session))
                    if job.backlog_last and latest is not None and session < latest:
                        backlog.add((job.name, session))
                elif (record or {}).get("status") != SUCCESS:
                    skipped.append({"job": job.name, "session": session.isoformat(),
                                    "why": skip_reason(record, now, latest)})
        order = {job.name: i for i, job in enumerate(self.settings.jobs)}
        # oldest session first, then config order; a backlog_last job's older sessions after all of that (T-3244: on 11 Nov
        # near_atm_band's first evening planned its backlog of 11 older sessions, ~40 min each, ahead of the newest session's
        # night jobs, and backtest_run and research_rules did not run that night)
        work.sort(key=lambda item: ((item[0].name, item[1]) in backlog, item[1], order[item[0].name]))
        return {"selected": work, "skipped": skipped}

    def plan(self, now: datetime, state: dict, only: set[str] | None = None) -> list[tuple[Job, date]]:
        return self.explain(now, state, only)["selected"]

    def _failed_candidates(self, now: datetime, state: dict):
        """(job, session, record) of the candidate records that wait on a timer (waits_on_timer). Only jobs holding such a
        record are planned (the loop asks every 30 s: planning every job's sessions took 2.4 s from a Windows-drive
        checkout, measured 11 Nov)."""
        jobs = state.get("jobs") if isinstance(state, dict) else None
        jobs = jobs if isinstance(jobs, dict) else {}
        for job in self.settings.jobs:
            records = jobs.get(job.name)
            if not isinstance(records, dict) or not any(waits_on_timer(r) for r in records.values()):
                continue
            pairs, _latest = self.candidates(job, now, state)
            for session, record in pairs:
                if waits_on_timer(record):
                    yield job, session, record

    def retry_wake(self, now: datetime, state: dict) -> RetryWake | None:
        """The earliest back-off retry of a record the plan selects once its time has come (see the module doc)."""
        best: RetryWake | None = None
        for job, session, record in self._failed_candidates(now, state):
            at = None if login_window_over(record, now) else _when(record.get("next_attempt_at"))
            if at is not None and (best is None or at < best.at):
                best = RetryWake(at, job.name, session.isoformat())
        return best

    def login_waiting(self, now: datetime, state: dict) -> list[tuple[str, str]]:
        """Candidate records that failed on a dead Kite login and whose window is still open."""
        out = []
        for job, session, record in self._failed_candidates(now, state):
            until = _when(record.get("retry_until"))
            if record.get("failure_class") == retry_policy.LOGIN_NEEDED and until is not None and until > now:
                out.append((job.name, session.isoformat()))
        return out
