"""One supervisor for every long-running background worker (ADR-2, review F12/F15/F17, T-250 WS-A).

Before this, the Orchestrator's lifespan created tasks and never looked at them again: an unhandled exception
(for example `sqlite3.OperationalError`) ended a worker for good and `/health` still said "healthy".

`Supervisor.spawn(name, factory)` wraps a coroutine factory so that
  * every exception is logged with its traceback and recorded as an Operations incident (`worker_failed`),
  * the worker is restarted after an exponential back-off (limits from config / env, below),
  * the state of each worker (running / restarting / failed / stale / stopped, last error, restarts, last
    heartbeat) is available to `/health` through `states()` / `ready()`.

The class has no Orchestrator imports so other modules (for example `mia/signal_engine`) can reuse it:
`Supervisor(record=callable_or_None)`; `record(event_name: str, data: dict)` receives incidents.

Environment (all optional, documented defaults):
  WORKER_BACKOFF_INITIAL_SECONDS (1), WORKER_BACKOFF_MAX_SECONDS (60),
  WORKER_FAILED_AFTER (5 consecutive failures flip the state to `failed`; restarts continue at the max back-off),
  WORKER_HEALTHY_AFTER_SECONDS (120 s of uninterrupted running resets the failure count).
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

_log = logging.getLogger(__name__)

RUNNING, RESTARTING, FAILED, STALE, STOPPED = "running", "restarting", "failed", "stale", "stopped"


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    try:
        value = float(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > minimum else default


@dataclass(frozen=True)
class SupervisorConfig:
    backoff_initial: float = 1.0
    backoff_max: float = 60.0
    failed_after: int = 5
    healthy_after: float = 120.0

    @classmethod
    def from_env(cls) -> "SupervisorConfig":
        return cls(backoff_initial=_env_float("WORKER_BACKOFF_INITIAL_SECONDS", 1.0),
                   backoff_max=_env_float("WORKER_BACKOFF_MAX_SECONDS", 60.0),
                   failed_after=max(1, int(_env_float("WORKER_FAILED_AFTER", 5))),
                   healthy_after=_env_float("WORKER_HEALTHY_AFTER_SECONDS", 120.0))


@dataclass
class Worker:
    name: str
    factory: Callable[[], Awaitable[Any]]
    required: bool = True
    max_silence: float | None = None       # seconds; None = no heartbeat required
    restart_on_exit: bool = True           # a worker that returns normally is restarted (loops should not return)
    state: str = STOPPED
    restarts: int = 0
    consecutive_failures: int = 0
    last_error: str | None = None
    last_error_at: str | None = None
    started_at: float | None = None        # monotonic
    last_beat: float | None = None         # monotonic
    task: asyncio.Task | None = field(default=None, repr=False)


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Supervisor:
    def __init__(self, record: Callable[[str, dict], None] | None = None, config: SupervisorConfig | None = None,
                 sleep: Callable[[float], Awaitable[None]] | None = None):
        self.record, self.config = record, config or SupervisorConfig.from_env()
        self._sleep = sleep or asyncio.sleep
        self.workers: dict[str, Worker] = {}
        self._stopping = False

    # -- registration -----------------------------------------------------------------------------------------
    def spawn(self, name: str, factory: Callable[[], Awaitable[Any]], *, required: bool = True,
              max_silence: float | None = None, restart_on_exit: bool = True) -> asyncio.Task:
        if name in self.workers and self.workers[name].task and not self.workers[name].task.done():
            raise ValueError(f"worker {name!r} is already running")
        self._stopping = False   # a spawn after stop() starts a new lifecycle (an app served twice, tests)
        worker = Worker(name, factory, required, max_silence, restart_on_exit)
        worker.last_beat = time.monotonic()
        self.workers[name] = worker
        worker.task = asyncio.get_running_loop().create_task(self._run(worker), name=f"worker:{name}")
        return worker.task

    def beat(self, name: str) -> None:
        """Heartbeat from inside a worker that declared `max_silence`."""
        worker = self.workers.get(name)
        if worker:
            worker.last_beat = time.monotonic()

    async def nap(self, name: str, seconds: float, chunk: float = 30.0) -> None:
        """Sleep `seconds` while beating for `name` at least every `chunk` seconds (T-261).

        A loop that calls this between passes proves it is alive while it waits, so its `max_silence` only has to
        cover one pass of real work plus one chunk, whatever its configured interval. A pass that hangs stops the
        beats and the worker turns `stale`."""
        self.beat(name)
        remaining = max(0.0, float(seconds))
        while remaining > 0:
            step = min(chunk, remaining)
            await self._nap_sleep(step)
            remaining -= step
            self.beat(name)

    async def _nap_sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    # -- the wrapper ------------------------------------------------------------------------------------------
    async def _run(self, worker: Worker) -> None:
        backoff = self.config.backoff_initial
        while not self._stopping:
            worker.state, worker.started_at = RUNNING, time.monotonic()
            worker.last_beat = worker.started_at
            error: BaseException | None = None
            try:
                await worker.factory()
                if not worker.restart_on_exit:
                    worker.state = STOPPED
                    return
                error = RuntimeError("worker returned unexpectedly")
            except asyncio.CancelledError:
                if self._stopping:
                    worker.state = STOPPED
                    raise
                error = RuntimeError("worker task was cancelled")   # killed from outside: treat as a failure
            except Exception as exc:    # noqa: BLE001 - the whole point is to catch everything
                error = exc
            if self._stopping:
                worker.state = STOPPED
                return
            ran_for = time.monotonic() - (worker.started_at or 0)
            if ran_for >= self.config.healthy_after:
                worker.consecutive_failures, backoff = 0, self.config.backoff_initial
            worker.consecutive_failures += 1
            worker.restarts += 1
            summary = f"{type(error).__name__}: {error}"[:300]
            worker.last_error, worker.last_error_at = summary, _iso()
            failed = worker.consecutive_failures >= self.config.failed_after
            worker.state = FAILED if failed else RESTARTING
            tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))[-3000:]
            _log.error("worker_failed name=%s restarts=%s consecutive=%s error=%s\n%s", worker.name, worker.restarts,
                       worker.consecutive_failures, summary, tb)
            self._record("worker_failed", {"worker": worker.name, "error": summary, "restarts": worker.restarts,
                                           "consecutive_failures": worker.consecutive_failures,
                                           "state": worker.state, "required": worker.required, "traceback": tb})
            try:
                await self._sleep(backoff)
            except asyncio.CancelledError:
                if self._stopping:
                    worker.state = STOPPED
                    raise
            backoff = min(self.config.backoff_max, backoff * 2)
        worker.state = STOPPED

    def _record(self, event: str, data: dict) -> None:
        if not self.record:
            return
        try:
            self.record(event, data)
        except Exception:   # an incident sink must never break supervision
            _log.warning("supervisor incident sink failed for %s", event, exc_info=True)

    # -- readout ----------------------------------------------------------------------------------------------
    def states(self) -> dict[str, dict[str, Any]]:
        now = time.monotonic()
        out: dict[str, dict[str, Any]] = {}
        for name, w in self.workers.items():
            state = w.state
            silent = None
            if state == RUNNING and w.max_silence and w.last_beat is not None:
                silent = round(now - w.last_beat, 1)
                if silent > w.max_silence:
                    state = STALE
            if state == RUNNING and w.task is not None and w.task.done():
                state = FAILED      # the wrapper itself is gone: nothing will restart it
            out[name] = {"state": state, "required": w.required, "restarts": w.restarts,
                         "last_error": w.last_error, "last_error_at": w.last_error_at,
                         "seconds_since_heartbeat": silent, "max_silence": w.max_silence}
        return out

    def readiness(self) -> dict[str, Any]:
        """T-261 /health/ready body: ready only when every REQUIRED worker is alive with a fresh heartbeat.
        `failing` names each required worker that is failed / stale, with its state and heartbeat age."""
        states = self.states()
        failing = [{"name": n, "state": s["state"], "seconds_since_heartbeat": s["seconds_since_heartbeat"],
                    "max_silence": s["max_silence"], "restarts": s["restarts"], "last_error": s["last_error"]}
                   for n, s in states.items() if s["required"] and s["state"] in (FAILED, STALE)]
        return {"ready": not failing, "failing": failing,
                "required": sorted(n for n, s in states.items() if s["required"]),
                "without_heartbeat": sorted(n for n, s in states.items() if s["required"] and not s["max_silence"])}

    def ready(self) -> tuple[bool, list[str]]:
        """(ok, names of required workers that are failed / stale / not running)."""
        bad = [n for n, s in self.states().items() if s["required"] and s["state"] in (FAILED, STALE)]
        return not bad, bad

    async def stop(self, timeout: float = 2.0) -> set:
        from orchestrator.shutdown import stop_tasks
        self._stopping = True
        return await stop_tasks([w.task for w in self.workers.values() if w.task], timeout=timeout)
