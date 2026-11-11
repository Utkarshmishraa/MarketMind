"""T-2992 (6 Nov service audit F16): the collector's event-loop lag gauge.

One event loop runs the ticks, the signal engine, the research lab, the scanner, warm-ups, contract-bar writes and
delivery POSTs. Work that blocks it delays every tick, and nothing showed that. This sampler sleeps ``SAMPLE_S`` and
records how much later than asked it woke up (the lag), only while ``active()`` says the session is open. ``summary``
is the ``loop_lag`` block of collector ``/health``: p95 and max over the last ``WINDOW_S``; above ``LIMIT_MS`` (an
UNCALIBRATED first value, no session has been measured yet) it is ``over_limit`` and one ``collector_loop_lag_high``
event is written per window. Observe-only: it never changes the health status, capture or signals.
"""
from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from typing import Callable

SAMPLE_S = 0.5           # how often the loop is probed
WINDOW_S = 300.0         # the p95 window (5 min)
LIMIT_MS = 250.0         # UNCALIBRATED: p95 lag above this is reported as over the limit


def p95(values: list[float]) -> float | None:
    """Nearest-rank 95th percentile; None for no samples."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


class LoopLag:
    def __init__(self, *, active: Callable[[], bool] = lambda: True, on_high: Callable[[dict], None] | None = None,
                 clock: Callable[[], float] = time.monotonic, sample_s: float = SAMPLE_S, window_s: float = WINDOW_S,
                 limit_ms: float = LIMIT_MS) -> None:
        self.active, self.on_high, self.clock = active, on_high, clock
        self.sample_s, self.window_s, self.limit_ms = sample_s, window_s, limit_ms
        self.samples: deque[tuple[float, float]] = deque()
        self.last_alert: float | None = None

    def record(self, at: float, lag_ms: float) -> None:
        self.samples.append((at, max(0.0, lag_ms)))
        while self.samples and self.samples[0][0] < at - self.window_s:
            self.samples.popleft()
        summary = self.summary(at)
        if summary["over_limit"] and (self.last_alert is None or at - self.last_alert >= self.window_s):
            self.last_alert = at
            if self.on_high is not None:
                self.on_high(summary)

    def summary(self, now: float | None = None) -> dict:
        now = self.clock() if now is None else now
        lags = [lag for at, lag in self.samples if at >= now - self.window_s]
        high = p95(lags)
        return {"p95_ms": None if high is None else round(high, 1),
                "max_ms": round(max(lags), 1) if lags else None, "samples": len(lags),
                "window_s": self.window_s, "limit_ms": self.limit_ms, "limit_status": "UNCALIBRATED",
                "over_limit": high is not None and high > self.limit_ms}

    async def run(self) -> None:
        while True:
            if not self.active():
                await asyncio.sleep(self.sample_s)
                continue
            start = self.clock()
            await asyncio.sleep(self.sample_s)
            end = self.clock()
            self.record(end, (end - start - self.sample_s) * 1000.0)
