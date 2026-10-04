"""In-memory asynchronous job manager for host-application requests.

Jobs run one at a time behind the single-inference lock (shared with chat and patch proposals), so a
busy GPU means "queued", not an error. A job belongs to the client that submitted it and is
invisible to others. Jobs can be cancelled, expire if they wait too long, and are discarded after a
retention period. Nothing is persisted here: results live only in memory for their retention.
"""
from __future__ import annotations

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

    @property
    def is_finished(self) -> bool:
        return self.finished is not None


class JobManager:
    def __init__(self, lock: threading.Lock, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = lock           # the app-wide single-inference lock
        self._clock = clock
        self._jobs: dict[str, Job] = {}
        self._guard = threading.Lock()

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
        deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
    ) -> str:
        deadline_seconds = min(MAX_DEADLINE_SECONDS, max(1.0, deadline_seconds))
        with self._guard:
            self._prune()
            job = Job(secrets.token_urlsafe(16), owner, self._clock(), self._clock() + deadline_seconds)
            self._jobs[job.job_id] = job
        threading.Thread(target=self._work, args=(job, run), daemon=True, name="aiad-job").start()
        return job.job_id

    def _work(self, job: Job, run: Callable[[threading.Event], dict[str, Any]]) -> None:
        # Queue behind the inference lock, waking regularly to honor cancellation and the deadline.
        while not self._lock.acquire(timeout=0.2):
            if job.cancel.is_set():
                self._finish(job, "cancelled")
                return
            if self._clock() > job.deadline:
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
