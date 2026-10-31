"""Server-sent events helpers for the streaming endpoints."""
from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

import anyio
from fastapi import Request

_DONE = object()
BUSY_EVENT = {
    "type": "error",
    "code": "BUSY",
    "message": "The local model is busy with another request. Try again when it finishes.",
}


def sse(event: dict[str, Any]) -> str:
    return "data: " + json.dumps(event, separators=(",", ":")) + "\n\n"


async def stream_sync_events(
    request: Request,
    lock: threading.Lock,
    make_events: Callable[[], Iterator[dict[str, Any]]],
    *,
    cancel: threading.Event | None = None,
) -> AsyncIterator[str]:
    """Drive a blocking event iterator from async code and stop when the client goes away.

    The single-inference lock is taken here, inside the generator, so it is released by the
    `finally` however the stream ends (done, error, Stop, disconnect, cancellation) and can never
    be left held by a response that was never started. A busy lock is reported as a normal event.
    The iterator is closed so any upstream model request is cancelled; a disconnect sets `cancel`
    for long tasks that check it between steps.
    """
    if not lock.acquire(blocking=False):
        yield sse(BUSY_EVENT)
        return
    events: Iterator[dict[str, Any]] | None = None
    try:
        events = make_events()
        while True:
            if await request.is_disconnected():
                if cancel is not None:
                    cancel.set()
                break
            event = await anyio.to_thread.run_sync(next, events, _DONE)
            if event is _DONE:
                break
            yield sse(event)
    except asyncio.CancelledError:
        if cancel is not None:
            cancel.set()
        raise
    finally:
        close = getattr(events, "close", None)
        try:
            if close is not None:
                await anyio.to_thread.run_sync(close)
        finally:
            lock.release()
