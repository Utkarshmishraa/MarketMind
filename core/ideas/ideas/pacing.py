"""Pass pacing of the live ideas worker: the one Kite history rate limiter, the bar-close pass grid and
the pass timing knobs (T-1499: moved from ideas/service.py unchanged)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta

from ideas import clock as clk
from shared.session import IST
from shared.contracts import engine_bars


class LimiterDeadline(Exception):
    """A history request was not granted before its deadline (not an error: retried next pass). T-3465: an urgent
    request with a deadline gives up too."""


class RateLimiter:
    """The one authority on Kite history request spacing: every request, from any task, waits here, so concurrency
    in the passes can only overlap round trips, never exceed ``per_second``. Non-urgent callers (the slow pass) yield
    to urgent ones (the fast pass), so a slow sweep cannot delay an entry trigger."""

    def __init__(self, per_second: float) -> None:
        self.interval, self.next_at, self.lock = 1 / per_second, 0.0, asyncio.Lock()
        self.urgent = 0
        self.granted = 0

    async def wait(self, urgent: bool = True, deadline: float | None = None) -> None:
        """``deadline`` (monotonic): a non-urgent caller still yielding when it passes gives up with
        ``LimiterDeadline`` (T-267: a slow-pass request used to wait for the fast lane without bound, past its pass
        budget, so the slow pass could run for many minutes and its 15-minute entries came hours late)."""
        if urgent:
            self.urgent += 1
        else:
            while self.urgent:
                if deadline is not None and clk.monotonic() > deadline:
                    raise LimiterDeadline()
                await clk.sleep(self.interval / 2)
        try:
            # T-3465 (live 13 Nov: the options lane did not see the 09:45 candle from 09:46 to 10:03, one late batch at
            # 10:03): an URGENT caller's ``deadline`` was ignored, so the lane's 1-minute reads (urgent, a 4 s budget)
            # queued behind every other urgent read for ~17 minutes and the lane skipped every close while that run
            # waited. A deadline now bounds the wait for the lock and the slot for urgent callers too (LimiterDeadline,
            # the slot not taken); no deadline = as before.
            # T-3617 (13 Nov 'Missed: seen 18 min after the 09:45 candle', the same at 10:03 on 11 and 12 Nov): with
            # only a bound, every lane read still gave up while the card and sweep reads (urgent, no deadline) kept the
            # lock queue full, so the trigger was first seen when the line cleared. An urgent caller with a deadline
            # (only the options lane's reads) reserves the next free slot directly, ahead of the queued line; the
            # spacing holds (a lock holder re-checks next_at after its sleep), and a slot past the deadline gives up.
            if urgent and deadline is not None:
                now = clk.monotonic()
                slot = max(now, self.next_at)
                if slot > deadline:
                    raise LimiterDeadline()
                self.next_at = slot + self.interval
                self.granted += 1
                if slot > now:
                    await clk.sleep(slot - now)
                return
            if deadline is not None:
                # polled on the service clock (as the non-urgent wait above), so a virtual clock bounds it the same way
                while self.lock.locked():
                    if clk.monotonic() > deadline:
                        raise LimiterDeadline()
                    await clk.sleep(self.interval / 2)
                left = deadline - clk.monotonic()
                if left < 0:
                    raise LimiterDeadline()
                try:   # free now, but queued waiters go first: still never past the deadline
                    await asyncio.wait_for(self.lock.acquire(), max(left, 0.001))
                except asyncio.TimeoutError:
                    raise LimiterDeadline() from None
                try:
                    now = await self._sleep_to_slot(deadline)
                    self.next_at = now + self.interval
                    self.granted += 1
                finally:
                    self.lock.release()
                return
            async with self.lock:
                now = await self._sleep_to_slot(None)
                # spacing counts from the actual grant: a stalled event loop can never cause a catch-up burst
                self.next_at = now + self.interval
                self.granted += 1
        finally:
            if urgent:
                self.urgent -= 1

    async def _sleep_to_slot(self, deadline: float | None) -> float:
        """The lock holder's wait for ``next_at`` (LimiterDeadline when it lies past ``deadline``); the clock after it.
        T-3617: a lane read may reserve that slot during the sleep (next_at moved): then wait for the new one. A clock
        that does not move while sleeping (the sandbox ManualClock: its waits only yield) waits once, as before."""
        now = clk.monotonic()
        while now < self.next_at:
            if deadline is not None and self.next_at > deadline:
                raise LimiterDeadline()
            target = self.next_at
            await clk.sleep(target - now)
            now = clk.monotonic()
            if self.next_at == target:   # nobody reserved it meanwhile
                break
        return now


def next_bar_close(now: datetime, minutes: int) -> datetime:
    """The first bar close of a ``minutes`` bar strictly after ``now``, on the day's bar grid (T-3149: the day's real open,
    shared.session.grid_open; 09:15 on a regular day is a multiple of 1, 5 and 15 minutes after midnight, so those closes
    sit on the clock multiples; Muhurat 8 Nov 2026 opens 14:20: 15-minute closes 14:35, 14:50). A day of unknown times has
    no bar grid: the loops keep the clock multiples, and nothing is decided on such a day (calendar_verified). T-3248: both
    grids are the one owner's (engine_bars.bucket_open: KNOWN_SESSION, else CLOCK)."""
    local = now.astimezone(IST)
    step = max(1, int(minutes))
    opened = engine_bars.bucket_open(local, step, engine_bars.KNOWN_SESSION)
    if opened is None:
        opened = engine_bars.bucket_open(local, step, engine_bars.CLOCK)
    return opened + timedelta(minutes=step)


@dataclass(frozen=True)
class PassTuning:
    """Timing knobs of the live passes (environment variables, documented defaults; none changes a level, target,
    stop or threshold). The history rate itself stays IDEAS_KITE_HISTORY_RPS (default 2.0/s, the Kite-safe value)."""
    concurrency: int = 4              # overlapping history requests (the limiter still spaces every one of them)
    fast_budget_s: float = 75.0       # a fast pass stops starting new symbols after this long
    slow_budget_s: float = 150.0
    cycle_sleep_s: float = 15.0       # pause after a FAILED fast pass (at least 30 s); T-267: a normal pass now waits
                                      # for the next 1-minute bar close + bar_settle_s instead of a fixed pause
    slow_interval_s: float = 300.0    # slow loop cadence, rounded to whole minutes: it starts bar_settle_s after each
                                      # bar close on that grid (300 s -> every 5-minute close, which includes the 15m)
    bar_settle_s: float = 5.0         # T-267: seconds after a bar close before its pass starts. An engineering margin
                                      # for Kite to publish the closed candle; NOT from a Kite document (unverified).
                                      # T-2166: kept below the history complete margin (10 s) on purpose: +5 s on the
                                      # fast pass put 15 of 1,069 live 26-28 Oct cards past latency_target_s, and on the
                                      # slow pass the T-267 harness staged-entry p90 went 62 -> 102.5 s (limiter overlap)
    latency_target_s: float = 90.0    # entry trigger recorded within this long after its bar CLOSED (T-267: stored
                                      # bar_time = event.at IS that close for every family, see _note_latency)
    hot_atr: float = 0.25             # an equity symbol this near (or beyond) its setup trigger goes first in the slow pass
    quote_screen: bool = True         # one batch quote per slow pass decides which equity symbols can trigger now
    stop_watch: bool = True           # T-939: one batch quote of the ACTIVE option ideas' contracts per fast pass
    # P4 (23 Oct 13:27-14:06 incident): health only, never a trading value. The ideas worker reports DEGRADED after
    # this many fast passes in a row ended in an exception, or when no fast pass completed for stall_s in session.
    # UNCALIBRATED (settings_registry ops.ideas_fast_pass_degraded_after / ops.ideas_fast_pass_stall_seconds).
    degraded_after: int = 3
    stall_s: float = 180.0

    @classmethod
    def from_env(cls, environ=None) -> "PassTuning":
        import os
        env = environ if environ is not None else os.environ

        def number(name: str, default: float, minimum: float) -> float:
            try:
                return max(minimum, float(env.get(name, default)))
            except (TypeError, ValueError):
                return default
        return cls(concurrency=int(number("IDEAS_FETCH_CONCURRENCY", cls.concurrency, 1)),
                   fast_budget_s=number("IDEAS_FAST_BUDGET_SECONDS", cls.fast_budget_s, 5),
                   slow_budget_s=number("IDEAS_SLOW_BUDGET_SECONDS", cls.slow_budget_s, 10),
                   cycle_sleep_s=number("IDEAS_CYCLE_SLEEP_SECONDS", cls.cycle_sleep_s, 1),
                   slow_interval_s=number("IDEAS_SLOW_INTERVAL_SECONDS", cls.slow_interval_s, 30),
                   bar_settle_s=number("IDEAS_BAR_SETTLE_SECONDS", cls.bar_settle_s, 0),
                   latency_target_s=number("IDEAS_LATENCY_TARGET_SECONDS", cls.latency_target_s, 10),
                   hot_atr=number("IDEAS_HOT_ATR", cls.hot_atr, 0.1),
                   quote_screen=str(env.get("IDEAS_QUOTE_SCREEN", "true")).lower() in {"1", "true", "yes"},
                   stop_watch=str(env.get("IDEAS_STOP_WATCH", "true")).lower() in {"1", "true", "yes"},
                   degraded_after=int(number("IDEAS_FAST_PASS_DEGRADED_AFTER", cls.degraded_after, 1)),
                   stall_s=number("IDEAS_FAST_PASS_STALL_SECONDS", cls.stall_s, 60))
