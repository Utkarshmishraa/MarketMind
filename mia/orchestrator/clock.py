"""T-1388 (Test a day 3/8): the one clock of the decisions engine path.

Every wall-clock read of the engine path (ideas service passes, liquidity, the idea store, the monitor / stop watch,
the alert service, the inbox and the helpers they call) goes through this module instead of ``datetime.now`` /
``time.time`` / ``time.monotonic`` / ``asyncio.sleep``. Live, the installed clock is ``RealClock``: the same calls
those modules made before, so live behaviour is unchanged. A Test-a-day sandbox run (replay_lab.sandbox, T-1390)
installs a simulated clock for its own process, so the engine decides at the recorded instant and cannot read the
time it is replayed at. The guard ``tests/ops/architecture/test_engine_clock_seam.py`` fails on a new direct read.

    from orchestrator import clock as clk
    clk.now()             aware UTC datetime (clk.now(IST) = the same instant in another zone)
    clk.today()           the IST calendar date of now()
    clk.ist_hhmm(at)      'HH:MM' of an instant in IST (the one formatter, T-1530)
    clk.epoch()           now() as seconds since the epoch (time.time())
    clk.monotonic()       seconds for ages, TTLs and pass deadlines (time.monotonic())
    await clk.sleep(s)    a wait (asyncio.sleep); a simulated clock only yields

One clock per process (a module global, not a context variable): worker threads and executor jobs of the engine read
the same clock as the event loop. ``use(clock)`` installs another one for a block and always restores the previous.
Decision support only: nothing here decides, approves or places anything.
"""
from __future__ import annotations

import asyncio
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Iterator, Protocol

import market_schedule

IST = market_schedule.IST   # the one IST zone (market_schedule owns it)


class Clock(Protocol):
    label: str

    def now(self) -> datetime: ...          # aware

    def monotonic(self) -> float: ...

    def epoch(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


class RealClock:
    """The live clock: exactly the reads the engine made before the seam."""
    label = "LIVE"

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def monotonic(self) -> float:
        return time.monotonic()

    def epoch(self) -> float:
        return time.time()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class ManualClock:
    """A clock that moves only when told (tests; the base of the sandbox's simulated clock). ``monotonic`` counts the
    seconds advanced since the start, so TTLs and pass deadlines follow simulated time; it never goes backwards.
    ``sleep`` only yields to the event loop: whoever drives the run owns time."""
    label = "SIMULATED"

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None or start.utcoffset() is None:
            raise ValueError("ManualClock needs an aware start time")
        self._at = start.astimezone(timezone.utc)
        self._mono = 0.0

    def now(self) -> datetime:
        return self._at

    def monotonic(self) -> float:
        return self._mono

    def epoch(self) -> float:
        return self._at.timestamp()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0)

    def advance(self, seconds: float) -> datetime:
        if seconds < 0:
            raise ValueError("a clock never goes backwards")
        self._at += timedelta(seconds=seconds)
        self._mono += seconds
        return self._at

    def set(self, at: datetime) -> datetime:
        """Move to ``at`` (aware, not before now)."""
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("ManualClock.set needs an aware time")
        return self.advance((at - self._at).total_seconds())


REAL = RealClock()
_current: Clock = REAL


def current() -> Clock:
    return _current


def install(clock: Clock) -> Clock:
    """Make ``clock`` the process clock; returns the one it replaced."""
    global _current
    previous, _current = _current, clock
    return previous


@contextmanager
def use(clock: Clock) -> Iterator[Clock]:
    previous = install(clock)
    try:
        yield clock
    finally:
        install(previous)


def now(tz: tzinfo = timezone.utc) -> datetime:
    at = _current.now()
    return at if tz is timezone.utc and at.tzinfo is timezone.utc else at.astimezone(tz)


def today() -> date:
    return now(IST).date()


def ist_hhmm(at: datetime | None) -> str | None:
    """T-1530: the one 'HH:MM' text of an instant in IST (None for None). Formatting only: it reads no clock."""
    return at.astimezone(IST).strftime("%H:%M") if at is not None else None


def epoch() -> float:
    return _current.epoch()


def monotonic() -> float:
    return _current.monotonic()


async def sleep(seconds: float) -> None:
    await _current.sleep(seconds)
