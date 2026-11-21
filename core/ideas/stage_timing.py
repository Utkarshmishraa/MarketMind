"""T-866: per-request stage timings for slow endpoints (the /monitor build first).

A build sets a dict with ``start()``; steps add their elapsed seconds with ``lap()`` or ``timed()``. The dict travels in a
context variable, so worker threads (asyncio.to_thread copies the context) and gathered tasks add to the same build's
dict and never to another request's. With no dict set every helper is a no-op. Measurement only: nothing is decided
from it.
"""
from __future__ import annotations

import contextlib
import contextvars
import time
from typing import Any, Callable

_STAGES: contextvars.ContextVar[dict | None] = contextvars.ContextVar("monitor_stages", default=None)


clock = time.monotonic   # for modules where the name "time" is datetime.time
COUNT_PREFIX = "count."   # T-4199: stages under this prefix are counts, never seconds (a duration sum or a slow line skips them)


def start() -> dict:
    stages: dict = {}
    _STAGES.set(stages)
    return stages


@contextlib.contextmanager
def scope():
    """``start()`` for one block only (T-3013: one ideas pass); the caller's own dict (or none) is back after it."""
    stages: dict = {}
    token = _STAGES.set(stages)
    try:
        yield stages
    finally:
        _STAGES.reset(token)


def current() -> dict | None:
    return _STAGES.get()


def lap(name: str, started: float) -> None:
    stages = _STAGES.get()
    if stages is not None:
        stages[name] = round(stages.get(name, 0.0) + time.monotonic() - started, 4)


def add(name: str, value: float) -> None:
    """A count (or any number) added to stage ``name``; no-op without a dict (T-3013: commits per pass)."""
    stages = _STAGES.get()
    if stages is not None:
        stages[name] = stages.get(name, 0) + value


def timed(name: str, fn: Callable[..., Any], *args, **kwargs) -> Any:
    """``fn(*args, **kwargs)`` with its elapsed time added to stage ``name`` (also when it raises)."""
    t = time.monotonic()
    try:
        return fn(*args, **kwargs)
    finally:
        lap(name, t)
