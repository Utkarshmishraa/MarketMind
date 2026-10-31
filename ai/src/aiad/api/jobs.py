"""In-memory asynchronous job manager for host-application requests.

Jobs run one at a time behind the single-inference lock (shared with chat and patch proposals), so a
busy GPU means "queued", not an error. A job belongs to the client that submitted it and is
invisible to others. Jobs can be cancelled, expire if they wait too long, and are discarded after a
retention period. Nothing is persisted here: results live only in memory for their retention.
"""
from __future__ import annotations

import heapq
import itertools
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

MAX_JOBS = 200
RETENTION_SECONDS = 3600.0
DEFAULT_DEADLINE_SECONDS = 600.0
MAX_DEADLINE_SECONDS = 3600.0
# T-2451, one timeout chain: a caller that waits for an answer sends its whole time budget
# (`constraints.budget_seconds`); the job (queue wait and every model attempt) ends REPLY_MARGIN_SECONDS before it, so
# AIAD answers ("timed out" at worst) while the caller still listens. The longest an analyze request may hold its HTTP
# connection open is MAX_ANSWER_WAIT_SECONDS (was a hidden 120 s cap below the Orchestrator's 150 s wait).
MAX_ANSWER_WAIT_SECONDS = 300.0
REPLY_MARGIN_SECONDS = 3.0


def answer_budget(constraints: dict[str, Any]) -> float | None:
    """Seconds AIAD may spend on a request whose caller waits (`budget_seconds` less the reply margin), at most
    MAX_ANSWER_WAIT_SECONDS; None when the caller sent no budget (it polls the job instead)."""
    raw = constraints.get("budget_seconds")
    if raw is None:
        return None
    try:
        budget = float(raw)
    except (TypeError, ValueError):
        return None
    if budget != budget or budget <= 0:   # NaN or not positive: no usable budget
        return None
    return max(1.0, min(MAX_ANSWER_WAIT_SECONDS, budget) - REPLY_MARGIN_SECONDS)
# Lower number runs first. Live signal validation must never wait behind background work (board T-102).
PRIORITIES = {"high": 0, "normal": 1, "low": 2}


@dataclass
class Job:
    job_id: str
    owner: str
    created: float
    deadline: float
    status: str = "queued"   # queued | running | done | error | cancelled | expired
    result: dict[str, Any] | None = None
    error: str | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    finished: float | None = None
    priority: str = "normal"

    @property
    def is_finished(self) -> bool:
        return self.finished is not None


class JobManager:
    def __init__(self, lock: threading.Lock, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = lock           # the app-wide single-inference lock
        self._clock = clock
        self._jobs: dict[str, Job] = {}
        self._guard = threading.Lock()
        self._turn = threading.Condition()
        self._waiting: list[tuple[int, int, str]] = []  # (priority, arrival, job_id) heap
        self._arrival = itertools.count()

    def _prune(self) -> None:
        now = self._clock()
        for key in [k for k, j in self._jobs.items() if j.finished is not None and now - j.finished > RETENTION_SECONDS]:
            del self._jobs[key]
        while len(self._jobs) >= MAX_JOBS:  # drop the oldest finished job, never a live one
            finished = [j for j in self._jobs.values() if j.is_finished]
            if not finished:
                raise OverflowError("too many jobs in flight")
            del self._jobs[min(finished, key=lambda j: j.finished or 0.0).job_id]

    def submit(
        self, owner: str, run: Callable[[threading.Event], dict[str, Any]],
        deadline_seconds: float = DEFAULT_DEADLINE_SECONDS, priority: str = "normal",
    ) -> str:
        deadline_seconds = min(MAX_DEADLINE_SECONDS, max(1.0, deadline_seconds))
        priority = priority if priority in PRIORITIES else "normal"
        with self._guard:
            self._prune()
            job = Job(secrets.token_urlsafe(16), owner, self._clock(), self._clock() + deadline_seconds, priority=priority)
            self._jobs[job.job_id] = job
        with self._turn:
            heapq.heappush(self._waiting, (PRIORITIES[priority], next(self._arrival), job.job_id))
        threading.Thread(target=self._work, args=(job, run), daemon=True, name="aiad-job").start()
        return job.job_id

    def _leave_queue(self, job: Job) -> None:
        with self._turn:
            self._waiting = [w for w in self._waiting if w[2] != job.job_id]
            heapq.heapify(self._waiting)
            self._turn.notify_all()

    def _work(self, job: Job, run: Callable[[threading.Event], dict[str, Any]]) -> None:
        # Wait until this job is first in priority order and the inference lock is free, waking regularly
        # to honor cancellation and the deadline. Chat and proposals take the same lock directly.
        while True:
            with self._turn:
                if self._waiting and self._waiting[0][2] == job.job_id and self._lock.acquire(blocking=False):
                    heapq.heappop(self._waiting)
                    break
                self._turn.wait(timeout=0.2)
            if job.cancel.is_set():
                self._leave_queue(job)
                self._finish(job, "cancelled")
                return
            if self._clock() > job.deadline:
                self._leave_queue(job)
                self._finish(job, "expired", error="the job waited too long for the local model")
                return
        try:
            if job.cancel.is_set():
                self._finish(job, "cancelled")
                return
            job.status = "running"
            try:
                result = run(job.cancel)
            except Exception:  # noqa: BLE001 - never leak raw exception text to a client
                self._finish(job, "error", error="the analysis failed unexpectedly")
                return
            self._finish(job, "cancelled" if job.cancel.is_set() else "done", result=result)
        finally:
            self._lock.release()
            with self._turn:
                self._turn.notify_all()

    def _finish(self, job: Job, status: str, result: dict[str, Any] | None = None, error: str | None = None) -> None:
        job.result, job.error, job.status, job.finished = result, error, status, self._clock()

    def get(self, job_id: str, owner: str) -> Job | None:
        job = self._jobs.get(job_id)
        return job if job is not None and job.owner == owner else None  # other clients' jobs do not exist

    def cancel(self, job_id: str, owner: str) -> bool:
        job = self.get(job_id, owner)
        if job is None or job.is_finished:
            return False
        job.cancel.set()
        return True

    def counts(self) -> dict[str, Any]:
        """T-1215: queue depth for the operations summary. In memory only: jobs of the last RETENTION_SECONDS."""
        with self._guard:
            statuses = [j.status for j in self._jobs.values()]
        by_status = {s: statuses.count(s) for s in sorted(set(statuses))}
        return {"queued": by_status.get("queued", 0), "running": by_status.get("running", 0),
                "by_status": by_status, "window_seconds": RETENTION_SECONDS}
