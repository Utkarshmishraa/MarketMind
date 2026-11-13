"""The one start-up warm for every web service (T-2198 in ideas; shared since T-3020).

After a restart a service's first page reads built their answers cold on the request path: imports inside the
handlers, config loads, the instrument catalogue, the list caches (live 5 Nov 2026 after 12-14 restarts, the 5 minutes
after a restart against the rest of the day: ideas p95 4.7 s vs 0.2 s, broker 0.81 s vs 0.15 s, trades 283 ms vs
79 ms). A service now sends itself ONE GET of each read its pages make first, in process through its own ASGI app (no
network, no port, the same middleware, handlers and caches as a browser read), once its loops are spawned. Each
service names its own reads (ideas: ideas/startup_warm.py; broker: src/services/startup_reads.py; trades:
trades/startup_reads.py); this module runs them.

Liveness and readiness are two different answers (T-3508 / T-3487, review 13 Nov 2026: ``ready()`` used to be True
when every read had FAILED, since any answer counted, or when the bound passed with reads unfinished):
- liveness: ``warming()`` is True while a started pass runs inside its bound (``settled()`` is False). A service
  reports not live while it warms: the compose healthcheck (``/health/live``) turns healthy only after the warm, inside
  its start_period (60 s, deploy/docker/compose.yaml) and well inside the post-deploy check's wait (180 s,
  scripts/post_deploy_check.py), and the services that depend on it start after it. The bound is kept for liveness,
  so a slow or failing source never holds the process start.
- readiness: ``ready()`` is True only when every REQUIRED read SUCCEEDED (a 2xx/3xx answer) and the pass settled. A
  service names its optional reads (``optional``): one that failed or is still running past the bound is reported
  ``degraded`` and does not hold readiness. ``snapshot()`` says which: state ``warm`` (every read succeeded),
  ``degraded`` (required ones succeeded), ``failed`` (a required read failed), ``incomplete`` (the bound passed with a
  required read still running), ``warming``, ``not_started`` or ``off``; and per read its status, seconds, whether it
  is required and its outcome (ok / failed / pending), so the System page and the health body show it.
A failed read is recorded and never retried here (the next browser read builds it as before); a required read that
failed keeps readiness false until the process restarts, which is the honest answer: the page it warms failed. The reads are GETs (a GET never writes, T-442) and run at
any hour: off-market each read serves its last good data as it would for a browser (shared.session rules inside the
reads themselves), so the warm needs no clock rule of its own. Each read is tagged as the warm's own
(X-MarketMind-Caller: startup-warm, T-2985), so the read-time measures leave it out. The pass's result is logged
through shared.observability (event ``startup_warm_done``). STARTUP_WARM_ENABLED=false switches it off (unit tests).
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Awaitable, Callable

Getter = Callable[[str, str], Awaitable[int]]
Reads = tuple[tuple[str, str], ...]
DEFAULT_BOUND_S = 20.0   # technical bound, no trading value: well inside the healthcheck start_period (60 s)

log = logging.getLogger(__name__)


def enabled() -> bool:
    return os.getenv("STARTUP_WARM_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


def asgi_getter(app, client: Callable[..., Any] | None = None) -> Getter:
    """One in-process GET through ``app`` (its middleware, handlers and caches); returns the status code. ``client``
    is the service's one AsyncClient factory (ideas: loopback_url.service_client, guard T-1381), called as
    ``client(None, transport=..., base_url=...)``; default a plain httpx.AsyncClient (in process: no TLS, no network)."""
    import httpx

    from shared.observability.client import STARTUP_WARM_CALLER
    make = client or (lambda timeout, **kw: httpx.AsyncClient(timeout=timeout, **kw))

    async def get(name: str, path: str) -> int:
        transport = httpx.ASGITransport(app=app)
        async with make(None, transport=transport, base_url="http://127.0.0.1") as http:
            response = await http.get(path, headers={"x-request-id": f"startup-warm-{name}",
                                                     "X-MarketMind-Caller": STARTUP_WARM_CALLER}, timeout=None)
            return response.status_code
    return get


def succeeded(result: dict | None) -> bool:
    """A warm read SUCCEEDED when it answered 2xx/3xx; an exception, a 4xx/5xx or no answer yet is not a success."""
    status = (result or {}).get("status")
    return isinstance(status, int) and 200 <= status < 400


class StartupWarm:
    """One warm pass per process. ``settled()`` (liveness) once every read answered or ``bound_s`` has passed since
    ``start``; ``ready()`` (readiness) only once settled AND every required read succeeded. ``optional`` names the
    reads whose failure is reported as degraded and never holds readiness; every other read is required."""

    def __init__(self, bound_s: float, reads: Reads, *, on: bool = True, service: str = "",
                 optional: frozenset[str] | set[str] | tuple[str, ...] = frozenset(),
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.bound_s, self.reads, self.on, self.service, self.monotonic = float(bound_s), reads, on, service, monotonic
        unknown = sorted(set(optional) - {n for n, _ in reads})
        if unknown:
            raise ValueError(f"optional warm reads not in the reads: {unknown}")
        self.optional = frozenset(optional)
        self.required = tuple(n for n, _ in reads if n not in self.optional)
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.results: dict[str, dict] = {}
        self.task: asyncio.Task | None = None
        self.reading: list[asyncio.Future] = []

    def start(self, get: Getter) -> asyncio.Task | None:
        """Start the warm pass on the running loop (call once, after the service's loops are spawned)."""
        if not self.on or self.task is not None:
            return self.task
        self.started_at = self.monotonic()
        self.task = asyncio.ensure_future(self.run(get))
        return self.task

    async def run(self, get: Getter) -> None:
        async def one(name: str, path: str) -> None:
            began = self.monotonic()
            try:
                status = await get(name, path)
                self.results[name] = {"status": status, "ms": round((self.monotonic() - began) * 1000)}
            except Exception as exc:  # noqa: BLE001 - a failed warm read is recorded; the next browser read builds it
                self.results[name] = {"status": None, "error": type(exc).__name__,
                                      "ms": round((self.monotonic() - began) * 1000)}
        tasks = self.reading = [asyncio.ensure_future(one(name, path)) for name, path in self.reads]
        # bounded: a read still running at the bound keeps running (its build fills the caches when it ends), but the
        # pass is over and liveness no longer waits for it (readiness reports it: incomplete or degraded)
        if tasks:
            await asyncio.wait(tasks, timeout=self.bound_s)
        self.finished_at = self.monotonic()
        snap = self.snapshot()
        log.log(logging.WARNING if snap["not_warmed"] else logging.INFO, "startup_warm_done",
                extra={"log_event": "startup_warm_done", "service": self.service, "state": snap["state"],
                       "seconds": round(self.finished_at - (self.started_at or self.finished_at), 1),
                       "reads": len(self.reads), "not_warmed": snap["not_warmed"],
                       "required_not_warmed": [n for n in snap["not_warmed"] if n not in self.optional]})

    def done(self) -> bool:
        """Every read answered (any status)."""
        return len(self.results) == len(self.reads)

    def settled(self) -> bool:
        """Liveness: the pass no longer holds the process (every read answered, or the bound passed)."""
        if not self.on:
            return True
        if self.started_at is None:
            return False
        return self.done() or self.monotonic() - self.started_at >= self.bound_s

    def complete(self) -> bool:
        """WARM_COMPLETE: every required read SUCCEEDED."""
        return self.started_at is not None and all(succeeded(self.results.get(n)) for n in self.required)

    def ready(self) -> bool:
        """Readiness: settled and every required read succeeded; a failed or unfinished required read is not ready."""
        if not self.on:
            return True
        return self.settled() and self.complete()

    def warming(self) -> bool:
        """True while a started pass runs inside its bound: ``/health/live`` answers 503 meanwhile. A pass that never
        started is not warming, so a liveness probe can never be held by a warm that did not run."""
        return self.on and self.started_at is not None and not self.settled()

    def read_status(self, name: str) -> dict:
        """One read's status for the health body / System page: status, seconds, required, outcome ok/failed/pending."""
        result = self.results.get(name)
        outcome = "pending" if result is None else "ok" if succeeded(result) else "failed"
        row = {"status": None if result is None else result.get("status"),
               "seconds": None if result is None else round(result.get("ms", 0) / 1000, 3),
               "required": name not in self.optional, "outcome": outcome}
        if result is not None and result.get("error"):
            row["error"] = result["error"]
        return row

    def state(self) -> str:
        if not self.on:
            return "off"
        if self.started_at is None:
            return "not_started"
        if not self.settled():
            return "warming"
        rows = [self.read_status(n) for n, _ in self.reads]
        if any(r["outcome"] == "failed" for r in rows if r["required"]):
            return "failed"
        if any(r["outcome"] == "pending" for r in rows if r["required"]):
            return "incomplete"
        return "warm" if all(r["outcome"] == "ok" for r in rows) else "degraded"

    def snapshot(self) -> dict:
        reads = {n: self.read_status(n) for n, _ in self.reads}
        return {"state": self.state(), "ready": self.ready(), "bound_s": self.bound_s,
                "required": list(self.required), "optional": sorted(self.optional), "reads": reads,
                "not_warmed": sorted(n for n, r in reads.items() if r["outcome"] != "ok")}

    def stop(self) -> None:
        for task in [self.task, *self.reading]:
            if task is not None and not task.done():
                task.cancel()

