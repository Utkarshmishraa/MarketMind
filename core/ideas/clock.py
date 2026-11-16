"""T-1388 (Test a day 3/8): the one clock of the decisions engine path.

Every wall-clock read of the engine path (ideas service passes, liquidity, the idea store, the monitor / stop watch,
the alert service, the inbox and the helpers they call) goes through this module instead of ``datetime.now`` /
``time.time`` / ``time.monotonic`` / ``asyncio.sleep``. Live, the installed clock is ``shared.session.SYSTEM_CLOCK``
(T-2167: the one real clock of every service), so live behaviour is unchanged. A Test-a-day sandbox run
(backtest.sandbox, T-1390) installs a simulated clock for its own process, so the engine decides at the recorded
instant and cannot read the time it is replayed at. The guard ``tests/ops/architecture/test_engine_clock_seam.py``
fails on a new direct read.

    from ideas import clock as clk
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
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Iterator, Protocol

import shared.session

IST = shared.session.IST   # the one IST zone (shared.session owns it)


class Clock(Protocol):
    label: str

    def now(self) -> datetime: ...          # aware

    def monotonic(self) -> float: ...

    def epoch(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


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


_current: Clock = shared.session.SYSTEM_CLOCK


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


def parse_iso_utc(value: str | None) -> datetime | None:
    """An ISO instant ('Z' allowed); a naive one is read as UTC; None for empty or unreadable text."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def parse_time(value) -> datetime | None:
    """``parse_iso_utc`` that also takes a datetime (a naive one is read as UTC)."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return parse_iso_utc(value)


def parse_aware(value) -> datetime | None:
    """An ISO instant that names its zone, else None (a naive time is never guessed)."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else None


def hhmm_of(value) -> str | None:
    """The IST 'HH:MM' of an ISO instant, None when unreadable."""
    try:
        return ist_hhmm(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except (TypeError, ValueError):
        return None


def epoch() -> float:
    return _current.epoch()


def monotonic() -> float:
    return _current.monotonic()


async def sleep(seconds: float) -> None:
    await _current.sleep(seconds)
