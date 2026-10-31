"""Run a blocking job on a worker thread and expose it as an event stream.

Same guarantees as the patch-proposal stream: heartbeats keep the connection alive, a client
disconnect sets the cancel flag, and closing the stream waits for the worker to finish so the
caller keeps the inference lock until the model is really free.
"""
from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Iterator
from typing import Any

_END = object()
Emit = Callable[[dict[str, Any]], None]


def thread_events(
    work: Callable[[Emit, threading.Event], None],
    cancel: threading.Event,
    *,
    heartbeat: float = 2.0,
) -> Iterator[dict[str, Any]]:
    events: queue.Queue[Any] = queue.Queue()

    def worker() -> None:
        try:
            work(events.put, cancel)
        except Exception:  # noqa: BLE001 - never leak raw exception text to the client
            events.put({"type": "error", "code": "INTERNAL", "message": "the analysis failed unexpectedly"})
        finally:
            events.put(_END)

    thread = threading.Thread(target=worker, daemon=True, name="aiad-work")
    thread.start()
    try:
        while True:
            try:
                item = events.get(timeout=heartbeat)
            except queue.Empty:
                yield {"type": "working"}
                continue
            if item is _END:
                return
            yield item
    finally:
        cancel.set()
        thread.join()  # keep the lock until the worker has really stopped
