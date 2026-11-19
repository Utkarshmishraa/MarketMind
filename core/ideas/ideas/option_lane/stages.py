"""T-4012 (alert p95 113 s against the 10 s target, 19 Nov 2026 scorecard: nobody could say which stage the seconds went
to): the per-stage timing record of one lane close. Each stage adds the seconds since the previous lap; counts say how
many times a wait or a read happened. Every decision written by the close carries the record in its lane log row
(quote_json ``stages``), so the next measurement is a read of the stored rows, not a guess.

    stages = Stages(deps.monotonic, wait_s=<seconds from the candle close to the start of this run>)
    ... await bars ...;  stages.lap("bars")
    stages.count("rereads")
    record = stages.record()      # {"seconds": {"wait": .., "bars": ..}, "counts": {"rereads": 1}}

Measurement only: nothing is decided from it. Pure (the clock is the caller's ``monotonic``).
"""
from __future__ import annotations

from typing import Callable

# the stages, in the order a close runs them (the record keeps only the ones that ran)
WAIT, BARS, TRIGGERS, CHOOSE, QUALIFY, QUOTES, REREAD, CHECKS, WRITE = (
    "wait", "bars", "triggers", "choose", "qualify", "quotes", "reread", "checks", "write")


class Stages:
    def __init__(self, monotonic: Callable[[], float], wait_s: float | None = None) -> None:
        self._now = monotonic
        self._last = monotonic()
        self.seconds: dict[str, float] = {} if wait_s is None else {WAIT: round(max(0.0, wait_s), 3)}
        self.counts: dict[str, int] = {}

    def lap(self, name: str) -> None:
        """Add the seconds since the previous lap (or the start) to stage ``name``."""
        now = self._now()
        self.seconds[name] = round(self.seconds.get(name, 0.0) + max(0.0, now - self._last), 3)
        self._last = now

    def skip(self) -> None:
        """Restart the interval without crediting any stage (time spent in a callee that records its own)."""
        self._last = self._now()

    def count(self, name: str, n: int = 1) -> None:
        self.counts[name] = self.counts.get(name, 0) + n

    def record(self) -> dict:
        return {"seconds": dict(self.seconds), "counts": dict(self.counts)}
