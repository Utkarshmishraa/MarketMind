"""Completed-candle cache with single-flight for Kite historical reads (T-1173, MASTER-SPEC 6.3).

Cache-aside and non-authoritative: Kite stays the source of truth, the cache only saves repeat calls and is rebuilt
from Kite after a restart. Rules:

- A window is cached only when every bar it can contain has COMPLETED. Kite stamps a bar with its open, and intraday
  bars open on the 09:15 IST grid, so the last bar a window can hold opens at ``to`` aligned down to that grid
  (``last_bar_open``); the window is settled once that bar's end + COMPLETE_GRACE has passed (day bars: once ``to``
  is before today, IST). A window that can still hold the forming bar is never stored; identical concurrent reads of
  it still share one Kite call (single flight).
- T-1313: live callers ask up to the last COMPLETED bar (``to`` = its open + bar - 1 s), so their windows settle. Two
  ``to`` values strictly inside the same bar select the same bars whether Kite's ``to`` is inclusive or not, so they
  share one key (``window_key``); a ``to`` exactly on a bar open keeps its own key.
- A settled window wholly before today never changes and has no expiry (LRU only). A settled window that touches
  today expires after TODAY_TTL_SECONDS, so a late correction of today's bars is picked up.
- Errors and empty answers are never stored: the next read asks Kite again.
- Identical requests in flight share ONE upstream call; a caller that goes away does not cancel it for the others.

Counters (hits, misses, coalesced, upstream calls, errors, stores, evictions) are exposed on /health so the Kite
historical call rate can be measured before and after.
"""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

# Bound: entries AND candle rows. One minute-bar session is ~375 rows (~120 KB as Python lists), a 5-day warm-up
# window ~1,900 rows. 100,000 rows is ~30-40 MB worst case and stays the memory bound. T-1313: entries 256 -> 2048:
# live incremental windows hold 1-5 rows each (the 22 Oct cache was full at 256 entries with 444 evictions); 2048
# keys add well under 1 MB on top of the row bound. Least recently used windows go first.
MAX_ENTRIES = 2048
MAX_CANDLES = 100_000
MAX_CALLERS = 32            # T-1313: distinct caller tags counted separately (the rest count as "other")
# A settled window that touches today is kept this long (UNCALIBRATED: no Kite document says when a completed
# intraday bar is final; five minutes bounds how long a late correction could be hidden).
TODAY_TTL_SECONDS = 300.0
# A bar counts as completed only this long after its end (UNCALIBRATED margin for late ticks into a just-closed bar).
COMPLETE_GRACE_SECONDS = 10.0

_BAR_MINUTES = {"minute": 1, "3minute": 3, "5minute": 5, "10minute": 10, "15minute": 15, "30minute": 30,
                "60minute": 60}


def _naive_ist(value: datetime) -> datetime:
    return value.astimezone(IST).replace(tzinfo=None) if value.tzinfo else value


def last_bar_open(interval: str, end: datetime) -> datetime | None:
    """Open (naive IST) of the last bar a window ending at ``end`` can hold: ``end`` aligned down to the interval's
    grid (intraday: anchored at 09:15 IST, Kite's session open; day: midnight). None for an unknown interval."""
    end = _naive_ist(end)
    if interval == "day":
        return end.replace(hour=0, minute=0, second=0, microsecond=0)
    minutes = _BAR_MINUTES.get(interval)
    if minutes is None:
        return None
    anchor = end.replace(hour=9, minute=15, second=0, microsecond=0)
    step = timedelta(minutes=minutes)
    return anchor + step * ((end - anchor) // step)


def window_key(interval: str, end: datetime) -> str:
    """The ``to`` part of the cache key: a ``to`` strictly inside a bar is keyed by that bar's open (every such ``to``
    selects the same bars); a ``to`` exactly on a bar open, or an unknown interval, keeps its exact value."""
    end = _naive_ist(end)
    opened = last_bar_open(interval, end)
    if opened is None or opened == end:
        return end.strftime("%Y-%m-%d %H:%M:%S")
    return "in-bar " + opened.strftime("%Y-%m-%d %H:%M:%S")


def cache_policy(interval: str, end: datetime, now: datetime) -> float | None | bool:
    """False = not cacheable (the window can still hold the forming bar, or the interval is unknown);
    None = settled and wholly before today (no expiry); a number = settled but touches today (TTL seconds)."""
    end, now = _naive_ist(end), _naive_ist(now)
    if interval == "day":
        if end.date() >= now.date():
            return False
        return None
    minutes = _BAR_MINUTES.get(interval)
    if minutes is None:
        return False
    if last_bar_open(interval, end) + timedelta(minutes=minutes, seconds=COMPLETE_GRACE_SECONDS) > now:
        return False
    return TODAY_TTL_SECONDS if end.date() >= now.date() else None


class CandleCache:
    def __init__(self, *, max_entries: int = MAX_ENTRIES, max_candles: int = MAX_CANDLES,
                 clock=time.monotonic, now=lambda: datetime.now(IST)):
        self.max_entries, self.max_candles = max_entries, max_candles
        self._clock, self._now = clock, now
        self._entries: OrderedDict[tuple, tuple[float | None, list]] = OrderedDict()   # key -> (expires_at, candles)
        self._candles = 0
        self._inflight: dict[tuple, asyncio.Future] = {}
        self.counters = {"hits": 0, "misses": 0, "coalesced": 0, "upstream_calls": 0, "upstream_errors": 0,
                         "stored": 0, "not_cacheable": 0, "evicted": 0}
        self.by_caller: dict[str, dict[str, int]] = {}   # T-1313: who reads the history budget (caller tag)

    def _count(self, caller: str, name: str) -> None:
        self.counters[name] += 1
        if caller not in self.by_caller and len(self.by_caller) >= MAX_CALLERS:
            caller = "other"
        row = self.by_caller.setdefault(caller, {"hits": 0, "misses": 0, "coalesced": 0, "upstream_calls": 0})
        row[name] += 1

    def stats(self) -> dict:
        return {**self.counters, "entries": len(self._entries), "candles": self._candles,
                "by_caller": {name: dict(row) for name, row in sorted(self.by_caller.items())},
                "limits": {"max_entries": self.max_entries, "max_candles": self.max_candles,
                           "today_ttl_seconds": TODAY_TTL_SECONDS, "complete_grace_seconds": COMPLETE_GRACE_SECONDS}}

    def _drop(self, key: tuple) -> None:
        _, candles = self._entries.pop(key)
        self._candles -= len(candles)

    def _store(self, key: tuple, ttl: float | None, candles: list) -> None:
        if not candles or len(candles) > self.max_candles:
            return
        if key in self._entries:
            self._drop(key)
        self._entries[key] = (None if ttl is None else self._clock() + ttl, candles)
        self._candles += len(candles)
        self.counters["stored"] += 1
        while len(self._entries) > self.max_entries or self._candles > self.max_candles:
            self._drop(next(iter(self._entries)))
            self.counters["evicted"] += 1

    async def get(self, key: tuple, interval: str, end: datetime, fetch, caller: str = "unknown") -> list:
        """Candles for ``key`` from the cache, else from ONE shared ``fetch()`` (the upstream Kite call). ``caller`` is
        the requesting service's tag, counted per caller; a shared upstream call is counted for the caller that
        started it."""
        entry = self._entries.get(key)
        if entry is not None:
            expires, candles = entry
            if expires is None or self._clock() < expires:
                self._entries.move_to_end(key)
                self._count(caller, "hits")
                return list(candles)
            self._drop(key)
        self._count(caller, "misses")
        loop = asyncio.get_running_loop()
        task = self._inflight.get(key)
        if task is not None and not task.done() and task.get_loop() is loop:
            self._count(caller, "coalesced")
        else:
            policy = cache_policy(interval, end, self._now())
            self._count(caller, "upstream_calls")
            task = asyncio.ensure_future(self._fetch(key, policy, fetch))
            self._inflight[key] = task

            def _done(t, key=key):
                if self._inflight.get(key) is t:
                    self._inflight.pop(key, None)
                if not t.cancelled():
                    t.exception()             # retrieved here; every waiter still gets it raised
            task.add_done_callback(_done)
        return list(await asyncio.shield(task))

    async def _fetch(self, key: tuple, policy, fetch) -> list:
        try:
            candles = await fetch()
        except BaseException:
            self.counters["upstream_errors"] += 1
            raise                                 # never cached: the next read asks Kite again
        if policy is False:
            self.counters["not_cacheable"] += 1
        else:
            self._store(key, policy, candles)
        return candles
