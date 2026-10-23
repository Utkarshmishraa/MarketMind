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

T-563: on 9 Oct 15:00-15:31 the culprit was lost. Both sinks cut from the END: ``sanitize()`` keeps the first 500 chars
of every string field (``operational_events``) and the journal keeps the first ``message_max_chars`` (2000) of the
message. The full stack is outermost-first, so only click/uvicorn/middleware frames survived. The innermost
``INNER_FRAMES`` frames are now logged FIRST, newest first, in compact ``file:line func`` form: in ``culprit`` (the
innermost Orchestrator frame), in ``inner_stack_1..n`` (each under the 500-char cut) and at the head of the message.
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
INNER_FRAMES = 25
FIELD_LIMIT = 480   # market_observability.client.sanitize() keeps the first 500 chars of a string field
OTHER_FRAMES = 12


def _emit(message: str, level: int, fields: dict) -> None:
    _log.log(level, "%s %s", message, " ".join(f"{k}={v}" for k, v in fields.items() if k != "stack"),
             extra={"log_event": message, "log_fields": fields})


# T-1568 (23 Oct: 47 stalls over 2 s, but nothing said how often the loop was late by less): counters of every
# lag_monitor wake-up since the process started, read by /api/orchestrator/status ("event_loop"). Observer only.
LAG_BUCKETS_MS = (100, 500, 2000)


class LagCounter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.samples = 0
        self.over = {ms: 0 for ms in LAG_BUCKETS_MS}
        self.max_ms = 0
        self.last_over_2s_at: float | None = None
        self.started_at = time.time()

    def record(self, lag_seconds: float) -> None:
        ms = max(0, int(lag_seconds * 1000))
        with self._lock:
            self.samples += 1
            self.max_ms = max(self.max_ms, ms)
            for bucket in LAG_BUCKETS_MS:
                if ms > bucket:
                    self.over[bucket] += 1
            if ms > LAG_BUCKETS_MS[-1]:
                self.last_over_2s_at = time.time()

    def snapshot(self) -> dict:
        with self._lock:
            return {"samples": self.samples, "max_lag_ms": self.max_ms,
                    **{f"lag_over_{ms}ms": n for ms, n in self.over.items()},
                    "last_over_2000ms_at": self.last_over_2s_at, "since": self.started_at,
                    "interval_ms": int(INTERVAL_SECONDS * 1000)}


COUNTER = LagCounter()


def stats() -> dict:
    """The lag counters of this process (T-1568)."""
    return COUNTER.snapshot()


async def lag_monitor(threshold: float = THRESHOLD_SECONDS, interval: float = INTERVAL_SECONDS,
                      clock: Callable[[], float] = time.monotonic, sentinel: "StallSentinel | None" = None,
                      beat: Callable[[], None] | None = None, counter: LagCounter | None = None) -> None:
    """Forever: sleep ``interval`` and log ``event_loop_lag`` when the wake-up is more than ``threshold`` s late."""
    counter = counter or COUNTER
    while True:
        started = clock()
        await asyncio.sleep(interval)
        now = clock()
        if sentinel is not None:
            sentinel.tick(now)
        if beat is not None:
            beat()
        lag = now - started - interval
        counter.record(lag)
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


def _short(frame_summary) -> str:
    parts = frame_summary.filename.replace("\\", "/").rsplit("/", 2)
    return f"{'/'.join(parts[-2:])}:{frame_summary.lineno} {frame_summary.name}"


def inner_frames(frame, limit: int = INNER_FRAMES) -> list[str]:
    """The innermost ``limit`` frames of ``frame``'s stack, NEWEST FIRST, as compact ``dir/file.py:line func``."""
    if frame is None:
        return []
    return [_short(f) for f in reversed(traceback.extract_stack(frame, limit=limit))]


def pack(frames: list[str], limit: int = FIELD_LIMIT) -> list[str]:
    """Join frames with ' < ' into chunks of at most ``limit`` chars (a frame longer than that is cut alone)."""
    chunks: list[str] = []
    current = ""
    for item in frames:
        item = item[:limit]
        candidate = f"{current} < {item}" if current else item
        if len(candidate) > limit:
            chunks.append(current)
            current = item
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _culprit(frame) -> str:
    """The innermost Orchestrator frame (the blocking call site; the generic ``storage.Repository.connect`` plumbing
    is skipped), else the innermost frame."""
    summaries = traceback.extract_stack(frame) if frame is not None else []
    for summary in reversed(summaries):
        path = summary.filename.replace("\\", "/")
        if "/orchestrator/" in path and not path.endswith(("/loop_watchdog.py", "/orchestrator/storage.py")):
            return _short(summary)
    return _short(summaries[-1]) if summaries else "unavailable"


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
        inner = inner_frames(frame)
        stack = "".join(traceback.format_stack(frame))[-4000:] if frame is not None else "unavailable"
        # The other threads too: when the loop waits on a SQLite lock, the holder is usually a worker thread.
        # Innermost first and under the 500-char cut, so the holder's call site survives the sinks too.
        names = {t.ident: t.name for t in threading.enumerate()}
        others = {str(names.get(ident, ident)): " < ".join(inner_frames(f, OTHER_FRAMES))[:FIELD_LIMIT]
                  for ident, f in frames.items()
                  if ident not in (self.loop_thread_id, threading.get_ident()) and _interesting(f)}
        record = {"event_loop_lag_ms": int(silent * 1000), "threshold_ms": int(self.threshold * 1000),
                  "culprit": _culprit(frame)[:FIELD_LIMIT]}
        for n, chunk in enumerate(pack(inner), 1):
            record[f"inner_stack_{n}"] = chunk
        record.update({"stack": stack, "other_threads": others})
        self._reported = True
        # The journal keeps the HEAD of the message: culprit and innermost frames first, the full stack after.
        _log.error("event_loop_blocked event_loop_lag_ms=%d culprit=%s\ninner (newest first): %s\n"
                   "-- other threads (newest first):%s\n-- full loop stack (outermost first):\n%s",
                   record["event_loop_lag_ms"], record["culprit"], " < ".join(inner),
                   "".join(f"\n{n}: {st}" for n, st in others.items()), stack,
                   extra={"log_event": "event_loop_blocked", "log_fields": record})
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
