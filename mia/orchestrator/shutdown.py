"""Prompt SIGTERM stop for the Orchestrator (T-223).

uvicorn handles SIGTERM by closing idle connections and then waiting, with no default limit, for every open
response to finish before it runs the lifespan shutdown. Long-lived responses (the decision SSE stream) never
finish on their own, so systemd's TimeoutStopSec expired and SIGKILLed the process on every restart.

`on_exit_signal` chains a callback in front of uvicorn's own SIGINT/SIGTERM handler: the callback ends such
responses, then uvicorn's handler runs unchanged. It is a no-op outside the main thread (TestClient, pytest).
"""
from __future__ import annotations

import asyncio
import signal
import threading
from typing import Callable

HANDLED = (signal.SIGINT, signal.SIGTERM)


def on_exit_signal(callback: Callable[[], None], loop: asyncio.AbstractEventLoop | None = None) -> Callable[[], None]:
    """Run `callback` on the event loop when SIGINT/SIGTERM arrives, then chain to the previous handler.
    Returns a function that restores the previous handlers (only where ours is still installed)."""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    loop = loop or asyncio.get_running_loop()
    previous: dict[int, object] = {}

    def handler(sig, frame):
        try:
            loop.call_soon_threadsafe(callback)
        except RuntimeError:  # loop already closed
            pass
        prior = previous.get(sig)
        if callable(prior):
            prior(sig, frame)
        elif prior == signal.SIG_DFL:
            signal.signal(sig, signal.SIG_DFL)
            signal.raise_signal(sig)

    for sig in HANDLED:
        previous[sig] = signal.signal(sig, handler)

    def restore() -> None:
        for sig, prior in previous.items():
            if signal.getsignal(sig) is handler and prior is not None:
                signal.signal(sig, prior)
    return restore


async def stop_tasks(tasks, timeout: float = 2.0) -> set:
    """Cancel background workers and wait at most `timeout` seconds; returns the tasks that did not finish
    (a worker blocked in synchronous code cannot be interrupted, but it must not hold the stop)."""
    tasks = [task for task in tasks if not task.done()]
    for task in tasks:
        task.cancel()
    if not tasks:
        return set()
    _, pending = await asyncio.wait(tasks, timeout=timeout)
    return pending
