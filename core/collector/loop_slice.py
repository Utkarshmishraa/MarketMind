"""T-3864: long work on the collector's one event loop runs in short slices, so its reads are answered in between.

The collector's tick drain and its quiet-minute flush run on the same event loop as every HTTP read of the service
(/ticks/latest, /bars). At a 5-minute close they used to run ~220 bar closes and their evaluations in one synchronous
step; market-data's tick read (0.3 s budget) and broker's chart read (0.25 s) gave up and went to Kite REST (17 Nov 2026:
108 times). A ``Slicer`` is asked between two whole units of work (one tick, one symbol) and gives the loop one turn
(``asyncio.sleep(0)``) once the current slice has run ``SLICE_S``. Short work never pauses, the order of the work never
changes, and a unit of work is never split. Wall time only bounds the slice; it decides nothing about the market.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

SLICE_S = 0.02   # UNCALIBRATED technical bound (no trading value): the longest step before a read waiting is answered


class Slicer:
    def __init__(self, slice_s: float = SLICE_S, clock: Callable[[], float] = time.perf_counter) -> None:
        self.slice_s, self.clock = slice_s, clock
        self.started = clock()
        self.pauses = 0

    async def maybe(self) -> None:
        """One loop turn when this slice has run ``slice_s``; otherwise nothing."""
        if self.clock() - self.started >= self.slice_s:
            await asyncio.sleep(0)
            self.pauses += 1
            self.started = self.clock()
