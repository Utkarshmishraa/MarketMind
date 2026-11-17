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

# UNCALIBRATED technical bound (no trading value): the longest step before a read waiting gets a loop turn. A read
# through uvicorn needs several turns (~7-8), and a drain and a flush may slice at once, so a read waits about
# turns x (drain step + flush step): 5 ms keeps that well inside market-data's 0.3 s and broker's 0.25 s budgets
# (review 17 Nov: at 20 ms a real POST /ticks/latest took 0.29 s while both ran).
SLICE_S = 0.005
# UNCALIBRATED technical bound (no trading value): how long a /bars or /indicators read waits for its symbol's ticks
# that a paused drain has spooled but not fed yet (Collector.wait_fed); inside broker's 0.25 s chart budget
READ_WAIT_S = 0.15


class Slicer:
    def __init__(self, slice_s: float = SLICE_S, clock: Callable[[], float] = time.perf_counter) -> None:
        self.slice_s, self.clock = slice_s, clock
        self.started = clock()
        self.pauses = 0

    async def maybe(self) -> bool:
        """One loop turn when this slice has run ``slice_s`` (True: other work may have run, re-check what it could
        change); otherwise nothing (False)."""
        if self.clock() - self.started < self.slice_s:
            return False
        await asyncio.sleep(0)
        self.pauses += 1
        self.started = self.clock()
        return True
