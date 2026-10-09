"""T-530: event-loop stall watchdog.

9 Oct 2026 the Orchestrator froze twice in market hours (even GET /health hung): synchronous SQLite writes ran on the
event-loop thread and each waited the full 30 s busy_timeout for a lock held elsewhere. Nothing in the logs said the
loop itself was blocked. Two cheap observers make the next stall visible:

* ``lag_monitor`` (a supervised coroutine) sleeps ``interval`` seconds and measures how late it wakes. A wake-up more
  than ``threshold`` seconds late is logged as ``event_loop_lag`` with ``event_loop_lag_ms`` (after the stall ends).
* ``StallSentinel`` (a daemon thread) notices DURING a stall that the loop has not ticked for ``threshold`` seconds
  and logs ``event_loop_blocked`` once per stall with the loop thread's current stack, so the blocking call is named.

Logging goes through the standard logger, which market_observability routes to the Operations collector.
Observers only: they never restart, cancel or change anything.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time
import traceback
from typing import Callable

_log = logging.getLogger(__name__)

THRESHOLD_SECONDS = 2.0
INTERVAL_SECONDS = 0.5


def _emit(message: str, level: int, fields: dict) -> None:
    _log.log(level, "%s %s", message, " ".join(f"{k}={v}" for k, v in fields.items() if k != "stack"),
             extra={"athena_event": message, "athena_fields": fields})


async def lag_monitor(threshold: float = THRESHOLD_SECONDS, interval: float = INTERVAL_SECONDS,
                      clock: Callable[[], float] = time.monotonic, sentinel: "StallSentinel | None" = None,
                      beat: Callable[[], None] | None = None) -> None:
    """Forever: sleep ``interval`` and log ``event_loop_lag`` when the wake-up is more than ``threshold`` s late."""
    while True:
        started = clock()
        await asyncio.sleep(interval)
        now = clock()
        if sentinel is not None:
            sentinel.tick(now)
        if beat is not None:
            beat()
        lag = now - started - interval
        if lag > threshold:
            _emit("event_loop_lag", logging.WARNING, {"event_loop_lag_ms": int(lag * 1000),
                                                      "threshold_ms": int(threshold * 1000)})


def _interesting(frame) -> bool:
    """A thread running Orchestrator code (idle pool threads and library loops are left out)."""
    while frame is not None:
        if "/orchestrator/" in frame.f_code.co_filename.replace("\\", "/"):
            return True
        frame = frame.f_back
    return False


class StallSentinel:
    """Daemon thread: when the loop's last tick is older than ``threshold`` s, log the loop thread's stack once."""

    def __init__(self, threshold: float = THRESHOLD_SECONDS, check_every: float = 0.5,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.threshold, self.check_every, self.clock = threshold, check_every, clock
        self.loop_thread_id: int | None = None
        self.last_tick = clock()
        self._reported = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self, now: float | None = None) -> None:
        if self._reported:
            _emit("event_loop_unblocked", logging.WARNING,
                  {"event_loop_lag_ms": int(((now or self.clock()) - self.last_tick) * 1000)})
        self.last_tick = now if now is not None else self.clock()
        self._reported = False

    def check(self) -> dict | None:
        """One check (the thread calls this every ``check_every`` s). Returns the logged record, if any."""
        if self._reported or self.loop_thread_id is None:
            return None
        silent = self.clock() - self.last_tick
        if silent <= self.threshold:
            return None
        frames = sys._current_frames()
        frame = frames.get(self.loop_thread_id)
        stack = "".join(traceback.format_stack(frame))[-4000:] if frame is not None else "unavailable"
        # The other threads too: when the loop waits on a SQLite lock, the holder is usually a worker thread.
        names = {t.ident: t.name for t in threading.enumerate()}
        others = {str(names.get(ident, ident)): "".join(traceback.format_stack(f, limit=8))[-2000:]
                  for ident, f in frames.items()
                  if ident not in (self.loop_thread_id, threading.get_ident()) and _interesting(f)}
        record = {"event_loop_lag_ms": int(silent * 1000), "threshold_ms": int(self.threshold * 1000), "stack": stack,
                  "other_threads": others}
        self._reported = True
        _log.error("event_loop_blocked event_loop_lag_ms=%d (loop thread stack below)\n%s%s", record["event_loop_lag_ms"],
                   stack, "".join(f"\n-- thread {n}:\n{st}" for n, st in others.items()),
                   extra={"athena_event": "event_loop_blocked", "athena_fields": record})
        return record

    def start(self, loop_thread_id: int | None = None) -> None:
        self.loop_thread_id = loop_thread_id or threading.get_ident()
        self.last_tick = self.clock()
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="loop-stall-sentinel", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.check_every):
            try:
                self.check()
            except Exception:  # noqa: BLE001 - an observer must never die loudly or affect the service
                pass
