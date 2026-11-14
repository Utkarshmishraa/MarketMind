"""One supervisor for every long-running background worker (ADR-2, review F12/F15/F17, T-250 WS-A).

Before this, the Orchestrator's lifespan created tasks and never looked at them again: an unhandled exception
(for example `sqlite3.OperationalError`) ended a worker for good and `/health` still said "healthy".

`Supervisor.spawn(name, factory)` wraps a coroutine factory so that
  * every exception is logged with its traceback and recorded as an Operations incident (`worker_failed`),
  * the worker is restarted after an exponential back-off (limits from config / env, below),
  * the state of each worker (running / restarting / failed / stale / stopped, last error, restarts, last
    heartbeat) is available to `/health` through `states()` / `ready()`.

Shared plumbing (T-2165, moved from orchestrator/supervisor.py): standard library only, so every service (decisions,
the batch scheduler, trades) uses the same class: `Supervisor(record=callable_or_None, clock=...)`;
`record(event_name: str, data: dict)` receives incidents.

T-1619 / T-2165: every time read (heartbeats, back-off waits, streak timers, incident stamps) goes through the `clock`
the CALLER passes (anything with `now()` aware, `monotonic()` and `async sleep(s)`). Decisions and its jobs pass the
engine clock seam `ideas.clock`, so a sandbox or a test that installs a ManualClock keeps simulated time;
a service off the engine path (trades) passes the one real clock, `shared.session.SYSTEM_CLOCK` (T-2167). There is
no default: a caller always names its clock.

Environment (all optional, documented defaults):
  WORKER_BACKOFF_INITIAL_SECONDS (1), WORKER_BACKOFF_MAX_SECONDS (60),
  WORKER_BACKOFF_JITTER (0.2: T-3510, each restart wait is the back-off times a random factor in (1 - jitter, 1], so
  workers that failed together do not restart in step; never longer than the back-off, seedable via ``rng``),
  WORKER_FAILED_AFTER (5 consecutive failures flip the state to `failed`; restarts continue at the max back-off),
  WORKER_HEALTHY_AFTER_SECONDS (120 s of uninterrupted running resets the failure count).

T-1002: a loop that keeps failing raises ONE Operations incident. Most loops catch their own errors so one bad pass
never ends them; they tell the supervisor how each pass went with `report(name, error_or_None)` (or a
`reporter(name)` callable handed to the component, like `beat`). A crash of the worker itself counts the same way.
When a loop has failed WORKER_INCIDENT_AFTER (10) passes in a row, or has been failing for
WORKER_INCIDENT_AFTER_SECONDS (300) with at least two failures, `worker_failing` is recorded once for that streak;
the first good pass afterwards records `worker_recovered` (the Batch / Operations page then drops the incident).
A single failed pass raises nothing. `supervisor_started` is recorded at the first spawn so the page can drop an
incident left open by an earlier process (its streak state did not survive the restart).

T-1002 (live check failed 22 Oct: 32 failed idea quote batches in a row, no incident): a shared module that is not
itself a spawned worker (the liquidity quote batch, `ideas/ideas/liquidity.py`, called from many readers) reports
through `report_process(name, error)`: the process's supervisor (the one that announced itself last, cleared again by
its `stop()`); nothing happens when none is running (a script, a unit test).

P4 (23 Oct 13:27-14:06: the ideas worker beat on while every fast pass failed): a loop can register a DEGRADED check
(`add_degraded_check(name, fn)`, fn() -> None when fine, else a dict with `reason`). Degraded is not dead: readiness
stays as it was (liveness), and `degraded()` / `readiness()["degraded"]` name the checks that say so. A check that
raises counts as degraded (fail closed).
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Protocol

_log = logging.getLogger(__name__)

class SupervisorClock(Protocol):
    def now(self) -> datetime: ...          # aware

    def monotonic(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


async def stop_tasks(tasks, timeout: float = 2.0) -> set:
    """Cancel background workers and wait at most `timeout` seconds; returns the tasks that did not finish
    (a worker blocked in synchronous code cannot be interrupted, but it must not hold the stop). T-223; moved here
    from ideas/shutdown.py with the supervisor (T-2165)."""
    tasks = [task for task in tasks if not task.done()]
    for task in tasks:
        task.cancel()
    if not tasks:
        return set()
    _, pending = await asyncio.wait(tasks, timeout=timeout)
    return pending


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
    backoff_jitter: float = 0.2           # T-3510: fraction of the back-off taken off at random (0 = exact waits)
    failed_after: int = 5
    healthy_after: float = 120.0
    incident_after: int = 10              # T-1002: consecutive failed passes that raise one incident
    incident_after_seconds: float = 300.0  # ... or this long failing (with at least two failures)

    @classmethod
    def from_env(cls) -> "SupervisorConfig":
        return cls(backoff_initial=_env_float("WORKER_BACKOFF_INITIAL_SECONDS", 1.0),
                   backoff_max=_env_float("WORKER_BACKOFF_MAX_SECONDS", 60.0),
                   backoff_jitter=min(1.0, _env_float("WORKER_BACKOFF_JITTER", 0.2, minimum=-1.0)),
                   failed_after=max(1, int(_env_float("WORKER_FAILED_AFTER", 5))),
                   healthy_after=_env_float("WORKER_HEALTHY_AFTER_SECONDS", 120.0),
                   incident_after=max(2, int(_env_float("WORKER_INCIDENT_AFTER", 10))),
                   incident_after_seconds=_env_float("WORKER_INCIDENT_AFTER_SECONDS", 300.0))


@dataclass
class Streak:
    """T-1002: consecutive failed passes of one loop (or one part of a loop, e.g. `monitor_quotes.equity`)."""
    failures: int = 0
    first_at: float | None = None          # monotonic time of the first failure of this streak
    first_at_iso: str | None = None
    error_class: str | None = None
    error: str | None = None
    raised: bool = False                   # the one incident of this streak has been recorded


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


class Supervisor:
    def __init__(self, record: Callable[[str, dict], None] | None = None, config: SupervisorConfig | None = None,
                 sleep: Callable[[float], Awaitable[None]] | None = None, *, clock: SupervisorClock,
                 rng: random.Random | None = None):
        self.record, self.config = record, config or SupervisorConfig.from_env()
        self._rng = rng or random.Random()   # T-3510: the back-off jitter (a seeded Random in tests)
        self.clock = clock
        self._sleep = sleep or clock.sleep   # the restart back-off wait
        self.workers: dict[str, Worker] = {}
        self._stopping = False
        self._announced = False
        # T-1002: failure streaks of loop passes (`report`) and of worker crashes (`_run`), kept apart so a loop that
        # runs for hours while every pass fails is not "healed" by merely staying alive.
        self.streaks: dict[str, Streak] = {}
        self._crash_streaks: dict[str, Streak] = {}
        self.degraded_checks: dict[str, Callable[[], dict | None]] = {}   # P4

    def _iso(self) -> str:
        return self.clock.now().isoformat()

    def add_degraded_check(self, name: str, check: Callable[[], dict | None]) -> None:
        """P4: ``check()`` returns None when ``name`` is fine, else a dict with at least ``reason``."""
        self.degraded_checks[name] = check

    def degraded(self) -> list[dict[str, Any]]:
        """P4: [{"name", "reason", ...}] for every registered check that reports DEGRADED (never raises)."""
        out = []
        for name, check in sorted(self.degraded_checks.items()):
            try:
                detail = check()
            except Exception as exc:   # noqa: BLE001 - a broken check is not "fine": fail closed
                detail = {"reason": f"degraded check failed: {type(exc).__name__}"}
            if detail:
                out.append({"name": name, **{k: v for k, v in dict(detail).items() if k != "name"}})
        return out

    # -- registration -----------------------------------------------------------------------------------------
    def spawn(self, name: str, factory: Callable[[], Awaitable[Any]], *, required: bool = True,
              max_silence: float | None = None, restart_on_exit: bool = True) -> asyncio.Task:
        if name in self.workers and self.workers[name].task and not self.workers[name].task.done():
            raise ValueError(f"worker {name!r} is already running")
        self._stopping = False   # a spawn after stop() starts a new lifecycle (an app served twice, tests)
        self.announce()
        worker = Worker(name, factory, required, max_silence, restart_on_exit)
        worker.last_beat = self.clock.monotonic()
        self.workers[name] = worker
        worker.task = asyncio.get_running_loop().create_task(self._run(worker), name=f"worker:{name}")
        return worker.task

    def announce(self) -> None:
        """T-1002: record `supervisor_started` once per supervisor (at the first spawn, or by a loop that only uses
        `report`): an incident left open by the previous process of this service is no longer current."""
        self.install()
        if not self._announced:
            self._announced = True
            self._record("supervisor_started", {"level": "INFO", "started_at": self._iso()})

    def install(self) -> None:
        """T-1002: make this the process's supervisor for `report_process` (a shared module's loop)."""
        global _PROCESS
        _PROCESS = self

    def beat(self, name: str) -> None:
        """Heartbeat from inside a worker that declared `max_silence`."""
        worker = self.workers.get(name)
        if worker:
            worker.last_beat = self.clock.monotonic()
            crash = self._crash_streaks.get(name)
            if crash and crash.failures and worker.state == RUNNING and worker.started_at is not None \
                    and self.clock.monotonic() - worker.started_at >= self.config.healthy_after:
                self._ok(name, crash)   # T-1002: a crashing worker that now stays up has recovered

    # -- T-1002: failure streaks -> one incident ---------------------------------------------------------------
    def report(self, name: str, error: BaseException | None = None) -> None:
        """How one pass of loop `name` went: `error` None = it worked. Never raises (supervision must not break a
        loop). `name` may name part of a loop (`monitor_quotes.equity`)."""
        try:
            if error is None:
                streak = self.streaks.get(name)
                if streak and streak.failures:
                    self._ok(name, streak)
            else:
                self._fail(name, self.streaks.setdefault(name, Streak()), error)
        except Exception:   # noqa: BLE001 - bookkeeping only; logged, the loop goes on
            _log.warning("supervisor_report_failed", extra={"worker": name}, exc_info=True)

    def reporter(self, name: str) -> Callable[[BaseException | None], None]:
        """A `report` bound to `name`, handed to a component the way `beat` is."""
        return lambda error=None: self.report(name, error)

    def _fail(self, name: str, streak: Streak, error: BaseException, *, source: str = "pass") -> None:
        now = self.clock.monotonic()
        streak.failures += 1
        if streak.first_at is None:
            streak.first_at, streak.first_at_iso = now, self._iso()
        streak.error_class, streak.error = type(error).__name__, f"{type(error).__name__}: {error}"[:300]
        failing_for = now - streak.first_at
        due = streak.failures >= self.config.incident_after or (
            streak.failures >= 2 and failing_for >= self.config.incident_after_seconds)
        if due and not streak.raised:
            streak.raised = True
            _log.error("worker_failing", extra={"worker": name, "consecutive_failures": streak.failures,
                                                "error_class": streak.error_class, "source": source})
            self._record("worker_failing", {"level": "ERROR", "severity": "INCIDENT", "worker": name,
                                            "source": source, "consecutive_failures": streak.failures,
                                            "failing_for_seconds": round(failing_for, 1),
                                            "failing_since": streak.first_at_iso, "error_class": streak.error_class,
                                            "error": streak.error})

    def _ok(self, name: str, streak: Streak) -> None:
        if streak.raised:
            _log.warning("worker_recovered", extra={"worker": name, "failures": streak.failures})
            self._record("worker_recovered", {"level": "INFO", "severity": "CLEARED", "worker": name,
                                              "failures": streak.failures, "failing_since": streak.first_at_iso,
                                              "failing_for_seconds": round(self.clock.monotonic() - (streak.first_at or 0), 1),
                                              "last_error_class": streak.error_class})
        streak.failures, streak.first_at, streak.first_at_iso, streak.raised = 0, None, None, False
        streak.error_class = streak.error = None

    def failing(self) -> list[dict[str, Any]]:
        """Open incidents of this process (for /health readers and tests)."""
        out = []
        for source, table in (("pass", self.streaks), ("crash", self._crash_streaks)):
            out += [{"worker": n, "source": source, "consecutive_failures": s.failures, "failing_since": s.first_at_iso,
                     "error_class": s.error_class} for n, s in table.items() if s.raised]
        return out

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
        await self.clock.sleep(seconds)

    # -- the wrapper ------------------------------------------------------------------------------------------
    async def _run(self, worker: Worker) -> None:
        backoff = self.config.backoff_initial
        while not self._stopping:
            worker.state, worker.started_at = RUNNING, self.clock.monotonic()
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
            ran_for = self.clock.monotonic() - (worker.started_at or 0)
            crash = self._crash_streaks.setdefault(worker.name, Streak())
            if ran_for >= self.config.healthy_after:
                worker.consecutive_failures, backoff = 0, self.config.backoff_initial
                if crash.failures:
                    self._ok(worker.name, crash)
            worker.consecutive_failures += 1
            worker.restarts += 1
            summary = f"{type(error).__name__}: {error}"[:300]
            worker.last_error, worker.last_error_at = summary, self._iso()
            failed = worker.consecutive_failures >= self.config.failed_after
            worker.state = FAILED if failed else RESTARTING
            tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))[-3000:]
            _log.error("worker_failed name=%s restarts=%s consecutive=%s error=%s\n%s", worker.name, worker.restarts,
                       worker.consecutive_failures, summary, tb)
            self._record("worker_failed", {"worker": worker.name, "error": summary, "restarts": worker.restarts,
                                           "consecutive_failures": worker.consecutive_failures,
                                           "state": worker.state, "required": worker.required, "traceback": tb})
            self._fail(worker.name, crash, error, source="crash")   # T-1002: one incident per streak
            try:
                await self._sleep(self.jittered(backoff))
            except asyncio.CancelledError:
                if self._stopping:
                    worker.state = STOPPED
                    raise
            backoff = min(self.config.backoff_max, backoff * 2)
        worker.state = STOPPED

    def jittered(self, backoff: float) -> float:
        """T-3510: the restart wait: ``backoff`` times a random factor in (1 - jitter, 1] (bounded: never longer than
        the back-off, never negative)."""
        jitter = max(0.0, min(1.0, self.config.backoff_jitter))
        return max(0.0, backoff * (1.0 - jitter * self._rng.random()))

    def _record(self, event: str, data: dict) -> None:
        if not self.record:
            return
        try:
            self.record(event, data)
        except Exception:   # an incident sink must never break supervision
            _log.warning("supervisor incident sink failed for %s", event, exc_info=True)

    # -- readout ----------------------------------------------------------------------------------------------
    def states(self) -> dict[str, dict[str, Any]]:
        now = self.clock.monotonic()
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
        degraded = self.degraded()
        return {"ready": not failing, "failing": failing,
                "degraded": [d["name"] for d in degraded], "degraded_detail": degraded,   # P4: never gates ready
                "required": sorted(n for n, s in states.items() if s["required"]),
                "without_heartbeat": sorted(n for n, s in states.items() if s["required"] and not s["max_silence"])}

    def ready(self) -> tuple[bool, list[str]]:
        """(ok, names of required workers that are failed / stale / not running)."""
        bad = [n for n, s in self.states().items() if s["required"] and s["state"] in (FAILED, STALE)]
        return not bad, bad

    async def stop(self, timeout: float = 2.0) -> set:
        global _PROCESS
        self._stopping = True
        if _PROCESS is self:
            _PROCESS = None
        return await stop_tasks([w.task for w in self.workers.values() if w.task], timeout=timeout)


_PROCESS: Supervisor | None = None   # T-1002: the running service's supervisor (install / announce; stop clears it)


def report_process(name: str, error: BaseException | None = None) -> None:
    """T-1002: `Supervisor.report` on the process's supervisor, for a shared module's loop; a no-op when none runs.
    Never raises."""
    supervisor = _PROCESS
    if supervisor is not None:
        supervisor.report(name, error)
