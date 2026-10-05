"""Run due jobs for recent trading sessions, recording per-job per-session results (missed-job recovery).

Rules:
- A job is due for a session once `job.due_at(session)` has passed (IST, exchange calendar).
- Each run looks at the last `recovery_sessions` sessions; `catch_up: each` runs every one not yet
  SUCCEEDED (oldest first), `catch_up: latest` only the newest due session.
- A SUCCESS is final: the job is never run again for that session unless forced.
- A missing module is SKIPPED with a reason (not a failure) and re-checked on the next run.
- State is written after every job, atomically, under an exclusive lock so the timer and the on-boot
  recovery run cannot overlap.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import signal
import subprocess
import sys
import time as _time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

from batch_scheduler.jobs import IST, MIA_ROOT, ExchangeCalendar, Job, Settings
from replay_lab.kite_session import EXIT_KITE_SESSION, MESSAGE as KITE_SESSION_MESSAGE

log = logging.getLogger("batch_scheduler")

SUCCESS, FAILED, TIMEOUT, SKIPPED = "SUCCESS", "FAILED", "TIMEOUT", "SKIPPED"
# T-216: severity of telemetry events. ERROR records reach the Operations collector as incidents, WARNING as
# warnings; everything else stays INFO.
EVENT_LEVELS = {"batch_job_failed": logging.ERROR, "batch_calendar_unverified": logging.WARNING}
EXIT_OK, EXIT_FAILED, EXIT_CONFIG, EXIT_BUSY = 0, 1, 2, 75


class LockBusy(RuntimeError):
    pass


@dataclass
class Outcome:
    job: str
    session: str
    status: str
    attempts: int
    exit_code: int | None
    reason: str | None
    started_at: str
    finished_at: str


def module_available(module: str) -> tuple[bool, str | None]:
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError) as exc:
        return False, f"module {module} not importable: {type(exc).__name__}"
    return (True, None) if found else (False, f"module {module} not installed yet")


def subprocess_executor(job: Job, argv: list[str], timeout: float) -> tuple[int | None, str | None]:
    """Run `python -m module argv` from the mia/ folder; output goes to the journal. Kills the whole
    process group on timeout."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(MIA_ROOT), os.getenv("PYTHONPATH")]))}
    posix = os.name == "posix"
    process = subprocess.Popen([sys.executable, "-m", job.module, *argv], cwd=MIA_ROOT, env=env,
                               start_new_session=posix)
    try:
        code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if posix:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            process.kill()
        process.wait()
        return None, f"timed out after {int(timeout)}s"
    return code, None if code == 0 else f"exit code {code}"


class StateStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data.setdefault("version", 1)
        data.setdefault("jobs", {})
        return data

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)

    @contextmanager
    def lock(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path.with_suffix(self.path.suffix + ".lock"), "a+")
        try:
            try:
                import fcntl
            except ImportError:  # Windows: tests only; the deployed runner is on Linux
                yield
                return
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise LockBusy("another batch_scheduler run holds the lock") from exc
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _log_event(event: str, **fields) -> None:
    """Route a scheduler event through market_observability (configured by the CLI) at its severity."""
    log.log(EVENT_LEVELS.get(event, logging.INFO), event, extra={"athena_event": event, "athena_fields": fields})


class Runner:
    def __init__(self, settings: Settings, *, executor: Callable = subprocess_executor,
                 module_check: Callable[[str], tuple[bool, str | None]] = module_available,
                 sleep: Callable[[float], None] = _time.sleep,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 emit: Callable[..., None] | None = None):
        self.settings = settings
        self.calendar = ExchangeCalendar(settings.calendar_file)
        self.state = StateStore(settings.state_file)
        self.executor, self.module_check, self.sleep, self.clock = executor, module_check, sleep, clock
        self.emit = emit or _log_event

    # ------------------------------------------------------------------ planning
    def plan(self, now: datetime, state: dict, only: set[str] | None = None) -> list[tuple[Job, date]]:
        today = now.astimezone(IST).date()
        work: list[tuple[Job, date]] = []
        for job in self.settings.jobs:
            if only and job.name not in only:
                continue
            days = self.calendar.recent_days(today, self.settings.recovery_sessions, job.trading_days_only)
            due = [d for d in days if job.due_at(d, self.settings.market_close) <= now]
            done = state["jobs"].get(job.name, {})
            succeeded = lambda d: (done.get(d.isoformat()) or {}).get("status") == SUCCESS  # noqa: E731
            if job.catch_up == "latest":
                work += [(job, due[-1])] if due and not succeeded(due[-1]) else []
            else:
                work += [(job, d) for d in due if not succeeded(d)]
        # Oldest session first, then config order, so dependent jobs of one session run in sequence.
        order = {job.name: i for i, job in enumerate(self.settings.jobs)}
        return sorted(work, key=lambda item: (item[1], order[item[0].name]))

    # ------------------------------------------------------------------ execution
    def _run_one(self, job: Job, session: date, previous: dict | None) -> Outcome:
        started = self.clock()
        prior_attempts = int((previous or {}).get("attempts") or 0)
        ok, reason = self.module_check(job.module)
        if not ok:
            return Outcome(job.name, session.isoformat(), SKIPPED, prior_attempts, None, reason,
                           started.isoformat(), self.clock().isoformat())
        status, code, attempts = FAILED, None, 0
        for attempt in range(job.max_retries + 1):
            if attempt:
                self.sleep(self.settings.retry_delay_seconds)
            attempts += 1
            self.emit("batch_job_start", job=job.name, session=session.isoformat(), attempt=attempt + 1)
            try:
                code, reason = self.executor(job, job.argv(session), job.timeout_seconds)
            except OSError as exc:
                code, reason = None, f"could not start: {type(exc).__name__}"
            if code == 0:
                status, reason = SUCCESS, None
                break
            if code == EXIT_KITE_SESSION:
                # Session study 2026-10-05: an invalid Kite token (logged in on the other machine) is one clear
                # reason, and a retry cannot fix it, so the job is not retried in this run (no Kite hammering).
                status, reason = FAILED, KITE_SESSION_MESSAGE
                break
            status = TIMEOUT if code is None and reason and reason.startswith("timed out") else FAILED
        return Outcome(job.name, session.isoformat(), status, prior_attempts + attempts, code, reason,
                       started.isoformat(), self.clock().isoformat())

    def _prune(self, state: dict, today: date) -> None:
        cutoff = (today - timedelta(days=self.settings.state_retention_days)).isoformat()
        for sessions in state["jobs"].values():
            for key in [k for k in sessions if k < cutoff]:
                del sessions[key]

    def run(self, *, only: set[str] | None = None, dry_run: bool = False,
            force_session: date | None = None) -> tuple[int, list[Outcome], list[tuple[str, str]]]:
        """Returns (exit code, outcomes, planned (job, session) pairs)."""
        now = self.clock()
        try:
            with self.state.lock():
                state = self.state.load()
                if force_session is not None:
                    planned = [(job, force_session) for job in self.settings.jobs if not only or job.name in only]
                else:
                    planned = self.plan(now, state, only)
                today = now.astimezone(IST).date()
                if not self.calendar.verified(today):
                    self.emit("batch_calendar_unverified", day=today.isoformat())
                pairs = [(job.name, day.isoformat()) for job, day in planned]
                if dry_run:
                    return EXIT_OK, [], pairs
                outcomes = []
                for job, session in planned:
                    sessions = state["jobs"].setdefault(job.name, {})
                    outcome = self._run_one(job, session, sessions.get(session.isoformat()))
                    sessions[session.isoformat()] = {k: v for k, v in asdict(outcome).items()
                                                     if k not in ("job", "session")}
                    self._prune(state, today)
                    self.state.save(state)
                    outcomes.append(outcome)
                    self.emit("batch_job_result", job=job.name, session=outcome.session, status=outcome.status,
                              attempts=outcome.attempts, exit_code=outcome.exit_code, reason=outcome.reason)
                    if outcome.status in (FAILED, TIMEOUT):
                        # T-216: a failed nightly job is an incident in the Operations collector, not just a
                        # journal line; the Batch page reads the same state (orchestrator/batch_health.py).
                        self.emit("batch_job_failed", severity="INCIDENT", job=job.name, session=outcome.session,
                                  status=outcome.status, attempts=outcome.attempts, exit_code=outcome.exit_code,
                                  reason=outcome.reason, finished_at=outcome.finished_at)
        except LockBusy as exc:
            self.emit("batch_runner_busy", reason=str(exc))
            return EXIT_BUSY, [], []
        failed = [o for o in outcomes if o.status in (FAILED, TIMEOUT)]
        return (EXIT_FAILED if failed else EXIT_OK), outcomes, pairs

    def status(self) -> dict:
        state = self.state.load()
        today = self.clock().astimezone(IST).date()
        rows = {}
        for job in self.settings.jobs:
            sessions = state["jobs"].get(job.name, {})
            ok = sorted(d for d, r in sessions.items() if r.get("status") == SUCCESS)
            rows[job.name] = {"module": job.module, "last_success_session": ok[-1] if ok else None,
                              "recent": {d: sessions[d].get("status") for d in sorted(sessions)[-5:]},
                              "calendar_verified_today": self.calendar.verified(today)}
        return rows
