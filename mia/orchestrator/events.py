"""In-memory UI fan-out after durable writes (T-586). History and the read APIs stay the recovery source.

One stream, ``GET /api/orchestrator/events`` (SSE), carries three event names:

* ``decision``: the full decision payload after it is persisted (unchanged).
* ``change``: a small invalidation hint ``{type, ids, seq, epoch, at, schema}`` published AFTER the write commits
  (new_idea, idea_state_changed, inbox_changed, alert_raised, alert_acked, position_changed, decision_recorded).
  It carries no data a page renders: the page re-reads its normal endpoint, so there is no second source of truth.
* ``resync``: the server could not deliver every event to this client (slow consumer, a Last-Event-ID older than the
  ring buffer or from an earlier process). The client re-reads everything once.

Contract: docs/ORCHESTRATOR_EVENTS.md. Design rules:

* Writers never block and never touch the event loop: ``publish`` takes a short thread lock (sequence + ring buffer
  append + one ``call_soon_threadsafe`` per subscriber), so a SQLite writer in a worker thread pays microseconds.
* Each subscriber has a bounded queue. When it is full the queue is cleared and a single ``resync`` replaces the
  backlog (no unbounded buffering, no writer back-pressure).
* Every event has an SSE id ``<epoch>-<seq>``; a reconnecting client's ``Last-Event-ID`` replays the missed events from
  a short ring buffer, or gets ``resync`` when they are gone.
* Store-level writes call ``note(conn, ...)``; the store's ``connect()`` calls ``flush(conn)`` after COMMIT and
  ``discard(conn)`` always, so a rolled-back write never announces a change.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from collections import deque
from orchestrator import clock as clk

_log = logging.getLogger(__name__)

_CLOSED = object()
_RESYNC = object()

SCHEMA = 1
CHANGE_TYPES = frozenset({"new_idea", "idea_state_changed", "inbox_changed", "alert_raised", "alert_acked",
                          "position_changed", "decision_recorded", "quote_freshness_changed",
                          "nifty_context_recorded",   # T-2144: a NIFTY context was recorded (re-read the card)
                          "monitor_changed"})   # T-1380: the /monitor snapshot was rebuilt (re-read it)
MAX_IDS = 50              # more ids in one change -> ids [] + truncated true (re-read the whole list)
RING_SIZE = 256           # Last-Event-ID replay window (events, not seconds)
QUEUE_SIZE = 256          # per-subscriber backlog before it is replaced by one resync
HEARTBEAT_SECONDS = 15.0
TELEMETRY_GAP_SECONDS = 30.0


class _Subscriber:
    __slots__ = ("bus", "loop", "queue", "overflow", "last_seq")

    def __init__(self, bus: "DecisionEvents", loop: asyncio.AbstractEventLoop, size: int) -> None:
        self.bus, self.loop = bus, loop
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=size)
        self.overflow = False
        self.last_seq = 0

    def offer(self, item) -> None:
        """Runs on the subscriber's loop (call_soon_threadsafe). Never blocks; a full queue becomes one resync."""
        if item is _CLOSED:
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(_CLOSED)
            return
        if self.overflow:
            return
        try:
            self.queue.put_nowait(item)
        except asyncio.QueueFull:
            self.overflow = True
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(_RESYNC)
            self.bus._count_drop("slow_consumer")


def _frame(name: str, event_id: str, data: dict) -> str:
    return f"event: {name}\nid: {event_id}\ndata: {json.dumps(data, allow_nan=False, default=str)}\n\n"


class DecisionEvents:
    """The Orchestrator's SSE fan-out bus (decisions + small change events). Thread-safe ``publish``/``change``."""

    def __init__(self, ring_size: int = RING_SIZE, queue_size: int = QUEUE_SIZE,
                 heartbeat_seconds: float = HEARTBEAT_SECONDS, telemetry=None) -> None:
        self.listeners: set[_Subscriber] = set()
        self.closed = False
        self.epoch = uuid.uuid4().hex[:8]       # a Last-Event-ID from an earlier process never replays
        self.queue_size, self.heartbeat_seconds = queue_size, heartbeat_seconds
        self.telemetry = telemetry              # market_observability TelemetryClient.emit (non-blocking) or None
        self._lock = threading.Lock()
        self._seq = 0
        self._type_seq: dict[str, int] = {}     # change type -> the sequence of its last hint (seq_for)
        self._ring: deque[tuple[int, str]] = deque(maxlen=ring_size)
        self._counts = {"published": 0, "changes": 0, "connects": 0, "disconnects": 0, "drops": 0,
                        "resync_slow_consumer": 0, "resync_gap": 0, "replayed": 0, "peak_subscribers": 0}
        self._last_emit: dict[str, float] = {}
        self._listeners: list = []              # T-602: in-process cache invalidation (see add_listener)

    @property
    def seq(self) -> int:
        """The last published sequence number (T-570: an unchanged seq means no committed change was announced)."""
        return self._seq

    def seq_for(self, types) -> tuple[int, ...]:
        """The sequence of the last change hint of each of ``types`` (0: none yet), in the given order. A read whose
        answer depends only on those types keys its kept answer on this instead of ``seq``, which also moves on every
        monitor rebuild and decision cycle (read_flights.KeptAnswers, perf sweep 30 Oct). Recorded under the publish
        lock before any subscriber is scheduled, so a read a hint triggered always sees that hint's sequence."""
        with self._lock:
            return tuple(self._type_seq.get(t, 0) for t in types)

    def add_listener(self, fn) -> None:
        """T-602: ``fn(body)`` runs in the writer's thread for every ``change`` hint, after it is published (the
        server's own read caches drop what the change names). A failing listener is logged, never raised."""
        with self._lock:
            self._listeners.append(fn)

    # ---------------------------------------------------------------- producers (any thread)
    def _publish(self, name: str, build, type_: str | None = None) -> int:
        with self._lock:
            self._seq += 1
            seq = self._seq
            if type_ is not None:
                self._type_seq[type_] = seq
            frame = _frame(name, f"{self.epoch}-{seq}", build(seq))
            self._ring.append((seq, frame))
            self._counts["published"] += 1
            for sub in tuple(self.listeners):
                self._schedule(sub, (seq, frame))
        return seq

    def _schedule(self, sub: _Subscriber, item) -> None:
        # Always via the loop's FIFO (also on the loop thread) so every subscriber sees events in seq order.
        try:
            sub.loop.call_soon_threadsafe(sub.offer, item)
        except RuntimeError:            # loop closed: the stream is gone
            self.listeners.discard(sub)

    def publish(self, decision) -> int | None:
        """The persisted decision (full payload, ``event: decision``) plus a ``decision_recorded`` change."""
        if decision is _CLOSED:         # backwards compatible: publish(_CLOSED) == close()
            self.close()
            return None
        seq = self._publish("decision", lambda _seq: decision)
        if isinstance(decision, dict):
            self.change("decision_recorded", [decision.get("decision_id")] if decision.get("decision_id") else [],
                        decision=decision.get("decision"))
        return seq

    def change(self, type_: str, ids=(), **extra) -> int | None:
        """Publish one small change hint. Never raises into the writer."""
        try:
            if type_ not in CHANGE_TYPES:
                raise ValueError(f"unknown change type {type_!r}")
            clean = [str(i) for i in dict.fromkeys(i for i in (ids or ()) if i not in (None, ""))]
            body = {"type": type_, "ids": clean[:MAX_IDS] if len(clean) <= MAX_IDS else [],
                    "at": clk.now().isoformat(), "schema": SCHEMA, "epoch": self.epoch}
            if len(clean) > MAX_IDS:
                body["truncated"] = True
                body["count"] = len(clean)
            body.update({k: v for k, v in extra.items() if v is not None and isinstance(v, (str, int, float, bool))})

            def build(seq):
                body["seq"] = seq
                return body
            with self._lock:
                self._counts["changes"] += 1
                listeners = tuple(self._listeners)
            seq = self._publish("change", build, type_)
            for fn in listeners:
                try:
                    fn(body)
                except Exception:  # noqa: BLE001 - a cache hook never fails the write
                    _log.warning("change_listener_failed type=%s", type_, exc_info=True)
            return seq
        except Exception:  # noqa: BLE001 - a UI hint must never fail the durable write that triggered it
            _log.warning("change_event_publish_failed type=%s", type_, exc_info=True)
            return None

    def close(self):
        """End every open SSE stream (T-223). uvicorn waits for open responses before running the lifespan
        shutdown, so an endless event stream would otherwise hold a SIGTERM stop until systemd's SIGKILL."""
        self.closed = True
        with self._lock:
            for sub in tuple(self.listeners):
                self._schedule(sub, _CLOSED)

    # ---------------------------------------------------------------- observability
    def stats(self) -> dict:
        with self._lock:
            return {**self._counts, "subscribers": len(self.listeners), "seq": self._seq, "epoch": self.epoch,
                    "ring_size": self._ring.maxlen, "ring_oldest": self._ring[0][0] if self._ring else None,
                    "queue_size": self.queue_size, "heartbeat_seconds": self.heartbeat_seconds}

    def _emit(self, event: str, force: bool = False, **data) -> None:
        """Throttled market_observability event (TelemetryClient.emit only enqueues; never blocks)."""
        if self.telemetry is None:
            return
        now = time.monotonic()
        if not force and now - self._last_emit.get(event, -1e9) < TELEMETRY_GAP_SECONDS:
            return
        self._last_emit[event] = now
        try:
            self.telemetry(event, **data, **self.stats())
        except Exception:  # noqa: BLE001 - telemetry never breaks the stream
            _log.debug("sse telemetry emit failed", exc_info=True)

    def _count_drop(self, reason: str) -> None:
        with self._lock:
            self._counts["drops"] += 1
            self._counts[f"resync_{reason}"] = self._counts.get(f"resync_{reason}", 0) + 1
        self._emit("sse_resync", level="WARNING", reason=reason)

    # ---------------------------------------------------------------- consumer (event loop)
    def _resume(self, last_event_id: str | None, sub: _Subscriber):
        """(frames to replay, resync reason | None) for a reconnecting client. The caller holds the lock and subscribes
        in the same critical section, so no event falls between the replay and the live queue."""
        sub.last_seq = self._seq
        if not last_event_id:
            return [], None
        epoch, _, raw = last_event_id.strip().rpartition("-")
        try:
            last = int(raw)
        except ValueError:
            return [], "bad_last_event_id"
        if epoch != self.epoch:
            return [], "restarted"
        if last >= self._seq:
            return [], None
        oldest = self._ring[0][0] if self._ring else self._seq + 1
        if last < oldest - 1:
            return [], "gap"
        frames = [frame for seq, frame in self._ring if seq > last]
        self._counts["replayed"] += len(frames)
        return frames, None

    def _resync_frame(self, reason: str) -> str:
        with self._lock:
            seq = self._seq
        return _frame("resync", f"{self.epoch}-{seq}", {"type": "resync", "reason": reason, "seq": seq,
                                                         "epoch": self.epoch, "schema": SCHEMA,
                                                         "at": clk.now().isoformat()})

    async def stream(self, last_event_id: str | None = None):
        if self.closed:
            return
        sub = _Subscriber(self, asyncio.get_running_loop(), self.queue_size)
        with self._lock:
            self.listeners.add(sub)
            self._counts["connects"] += 1
            self._counts["peak_subscribers"] = max(self._counts["peak_subscribers"], len(self.listeners))
            frames, reason = self._resume(last_event_id, sub)
        self._emit("sse_subscriber_connected")
        try:
            yield ': connected\n\n'
            if reason is not None:
                if reason == "gap" or reason == "restarted":
                    self._count_drop("gap")
                yield self._resync_frame(reason)
            for frame in frames:
                yield frame
            while not self.closed:
                try:
                    item = await asyncio.wait_for(sub.queue.get(), timeout=self.heartbeat_seconds)
                except asyncio.TimeoutError:
                    yield ': heartbeat\n\n'
                    continue
                if item is _CLOSED:
                    return
                if item is _RESYNC:
                    sub.overflow = False
                    with self._lock:
                        sub.last_seq = self._seq   # everything up to now is covered by the client's re-read
                    yield self._resync_frame("slow_consumer")
                    continue
                seq, frame = item
                if seq <= sub.last_seq:
                    continue
                sub.last_seq = seq
                yield frame
        finally:
            with self._lock:
                self.listeners.discard(sub)
                self._counts["disconnects"] += 1
            self._emit("sse_subscriber_disconnected")


# ------------------------------------------------------------------------- store hooks (worker threads)
_pending: dict[int, list] = {}
_pending_lock = threading.Lock()


def attach(idea_store, bus: DecisionEvents) -> None:
    """Let the live IdeaStore (and its Inbox) announce committed changes on ``bus``. Replay stores stay silent."""
    idea_store.change_bus = bus
    idea_store.inbox.change_bus = bus


def note(conn, bus, type_: str, ids=(), **extra) -> None:
    """Record a change made inside ``conn``'s open transaction; published by ``flush(conn)`` after COMMIT."""
    if bus is None:
        return
    with _pending_lock:
        _pending.setdefault(id(conn), []).append((bus, type_, list(ids or ()), extra))


def flush(conn) -> None:
    """Publish what ``conn`` committed, one coalesced change per (bus, type). Never raises."""
    with _pending_lock:
        items = _pending.pop(id(conn), None)
    if not items:
        return
    try:
        grouped: dict[tuple[int, str], list] = {}
        for bus, type_, ids, extra in items:
            entry = grouped.setdefault((id(bus), type_), [bus, [], dict(extra), True])
            entry[1].extend(ids)
            if entry[3] and entry[2] != extra:
                entry[3] = False
        for (_, type_), (bus, ids, extra, same) in grouped.items():
            bus.change(type_, ids, **(extra if same else {}))
    except Exception:  # noqa: BLE001 - the write has committed; a lost hint is covered by polling
        _log.warning("change_event_flush_failed", exc_info=True)


def discard(conn) -> None:
    with _pending_lock:
        _pending.pop(id(conn), None)
