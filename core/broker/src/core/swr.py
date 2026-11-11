"""The server's one stale-while-revalidate cache (T-1693/T-1689, 24 Oct 2026).

A read that needs a slow input (AIAD's status, the Session checks, an AIAD news page) used to wait for it whenever its
short cache had expired, so every page view after a quiet spell paid the slowest source (AIAD status ~0.4 s, an AIAD
news page ~0.2 s). Here a value younger than ``fresh_seconds`` is served as is; a value younger than
``stale_seconds`` is served at once while ONE background refresh replaces it; anything older (or nothing yet) is
loaded while the caller waits, one load per key at a time (concurrent callers share it). Every value carries the
wall-clock time it was measured, so callers label what they serve with that time, never with "now".

A failed load is not cached: the caller's own fallback (each loader returns its "unavailable" answer instead of
raising) decides what is shown. Thread based: the server's routes are plain ``def`` (FastAPI's worker threads).

Bounded (T-1734): keys come from query parameters, so the cache keeps at most ``max_keys`` entries and drops the
least recently USED one (a read moves its key to the newest end), and a per-key load lock lives only while a load
or refresh for that key is in flight (reference counted), so the lock table never outgrows the callers in flight.

Time-aware (T-2298): ``stale_seconds`` may be a zero-argument callable, read on every read, so a caller can let the
window follow the market schedule (e.g. no age limit outside the hours its answer is watched: the last measured value
is served, labelled with ``measured_at``, while one background refresh replaces it).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Callable, Generic, Hashable, Iterator, TypeVar, Union

V = TypeVar("V")
_log = logging.getLogger(__name__)


class SafeReason(Exception):
    """An exception whose class declares a fixed, reviewed reason safe for logs."""

    safe_reason: str = ""


class Entry(Generic[V]):
    __slots__ = ("value", "at", "measured_at")

    def __init__(self, value: V, at: float, measured_at: datetime) -> None:
        self.value, self.at, self.measured_at = value, at, measured_at


class SWRCache(Generic[V]):
    def __init__(self, name: str, load: Callable[[Hashable], V], fresh_seconds: float,
                 stale_seconds: Union[float, Callable[[], float]], max_keys: int = 32,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if not callable(stale_seconds) and stale_seconds < fresh_seconds:
            raise ValueError("stale_seconds must be >= fresh_seconds")
        self.name, self._load, self.fresh, self.stale, self.max_keys = name, load, fresh_seconds, stale_seconds, max_keys
        self._clock = clock
        self._entries: OrderedDict[Hashable, Entry[V]] = OrderedDict()
        self._refreshing: set[Hashable] = set()
        self._lock = threading.Lock()
        self._key_locks: dict[Hashable, list] = {}   # key -> [lock, callers using it]; gone when nobody holds it

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def peek(self, key: Hashable = None) -> Entry[V] | None:
        with self._lock:
            return self._entries.get(key)

    def _hit(self, key: Hashable) -> Entry[V] | None:
        """The entry for ``key``, marked most recently used. Caller holds ``self._lock``."""
        hit = self._entries.get(key)
        if hit is not None:
            self._entries.move_to_end(key)
        return hit

    @contextmanager
    def _key_lock(self, key: Hashable) -> Iterator[None]:
        with self._lock:
            slot = self._key_locks.setdefault(key, [threading.Lock(), 0])
            slot[1] += 1
        try:
            with slot[0]:
                yield
        finally:
            with self._lock:
                slot[1] -= 1
                if slot[1] == 0:
                    del self._key_locks[key]

    def _store(self, key: Hashable, value: V) -> Entry[V]:
        entry = Entry(value, self._clock(), datetime.now(timezone.utc))
        with self._lock:
            self._entries[key] = entry
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_keys:
                self._entries.popitem(last=False)
        return entry

    def _refresh(self, key: Hashable) -> None:
        try:
            with self._key_lock(key):
                self._store(key, self._load(key))
        except Exception as exc:  # noqa: BLE001 - the served value stays; the next stale read tries again
            safe_reason = getattr(exc, "safe_reason", "") if isinstance(exc, SafeReason) else ""
            reason = safe_reason if isinstance(safe_reason, str) and safe_reason else type(exc).__name__
            _log.warning("swr_refresh_failed cache=%s error=%s", self.name, reason)
        finally:
            with self._lock:
                self._refreshing.discard(key)

    def warm(self, key: Hashable = None, spawn: Callable[[Callable[[], None]], None] | None = None) -> bool:
        """T-2738: start ONE background load for ``key`` when nothing is held for it yet (a service start), so the first
        reader is served at once instead of waiting for every slow input. False when held or already loading."""
        with self._lock:
            start = key not in self._entries and key not in self._refreshing
            if start:
                self._refreshing.add(key)
        if start:
            run = (lambda: self._refresh(key))
            if spawn is None:
                threading.Thread(target=run, name=f"swr-{self.name}-warm", daemon=True).start()
            else:
                spawn(run)
        return start

    def aged_keys(self, older_than: float) -> list[Hashable]:
        """T-3210: the held keys whose value is at least ``older_than`` seconds old and not being loaded, oldest first."""
        now = self._clock()
        with self._lock:
            aged = [(entry.at, key) for key, entry in self._entries.items()
                    if now - entry.at >= older_than and key not in self._refreshing]
        return [key for _at, key in sorted(aged, key=lambda pair: pair[0])]

    def refresh(self, key: Hashable = None) -> bool:
        """T-3210: ONE load of ``key`` in the calling thread that replaces its value (a keeper ahead of the reads), or
        False when a load of it is already in flight. A failed load keeps the held value (``_refresh``)."""
        with self._lock:
            if key in self._refreshing:
                return False
            self._refreshing.add(key)
        self._refresh(key)
        return True

    def get(self, key: Hashable = None) -> Entry[V]:
        """The entry to serve for ``key`` (see the module doc)."""
        with self._lock:
            hit = self._hit(key)
        age = self._clock() - hit.at if hit else None
        if hit is not None and age < self.fresh:
            return hit
        if hit is not None and age < max(self.fresh, self.stale() if callable(self.stale) else self.stale):
            with self._lock:
                start = key not in self._refreshing
                if start:
                    self._refreshing.add(key)
            if start:
                threading.Thread(target=self._refresh, args=(key,), name=f"swr-{self.name}", daemon=True).start()
            return hit
        with self._key_lock(key):   # one load per key; a caller that waited reuses the load it waited for
            with self._lock:
                hit = self._entries.get(key)
            if hit is not None and self._clock() - hit.at < self.fresh:
                return hit
            return self._store(key, self._load(key))


class Keeper:
    """The server's one keeper of SWR answers ahead of their readers (T-3210 news pages, T-3257 the Session checks).

    Inside the hours ``active()`` names, a reader who comes back after longer than the cache's stale window waits for
    the slow source. A keeper pass re-reads, while ``active()`` holds, each key read in the last ``read_within`` seconds
    once its value is ``keep_seconds`` old (``wanted(key)`` may leave a key out), through the cache's own one-load-per-key
    refresh, so no reader waits for it. A key nobody read for ``read_within`` is dropped and left alone; outside
    ``active()`` nothing is re-read. Clock: the cache's (tests pin one clock for both)."""

    def __init__(self, name: str, cache: SWRCache, keep_seconds: float, read_within: float, tick_seconds: float,
                 active: Callable[[], bool], wanted: Callable[[Hashable], bool] = lambda key: True) -> None:
        self.name, self.cache, self.keep_seconds, self.read_within = name, cache, keep_seconds, read_within
        self.tick_seconds, self.active, self.wanted = tick_seconds, active, wanted
        self.read_at: dict[Hashable, float] = {}   # key -> the cache clock's time a reader last asked for it
        self._thread: threading.Thread | None = None
        self._stop: threading.Event | None = None

    def note(self, key: Hashable = None) -> None:
        """A reader asked for ``key`` (call it on every read)."""
        self.read_at[key] = self.cache._clock()

    def keep(self) -> int:
        """One pass; the loads it made."""
        if not self.active():
            return 0
        now = self.cache._clock()
        for key in [k for k, at in list(self.read_at.items()) if now - at > self.read_within]:
            self.read_at.pop(key, None)
        made = 0
        for key in self.cache.aged_keys(self.keep_seconds):
            if key in self.read_at and self.wanted(key):
                made += self.cache.refresh(key)
        return made

    def start(self) -> None:
        """Start the keeper thread once per process (the broker's lifespan; never in unit tests)."""
        if self._thread is not None and self._thread.is_alive():
            return
        stop = threading.Event()

        def run() -> None:
            while not stop.wait(self.tick_seconds):
                try:
                    self.keep()
                except Exception as exc:  # noqa: BLE001 - a failed pass leaves the kept values as they are; the next tries
                    _log.warning("swr_keeper_pass_failed keeper=%s error=%s", self.name, type(exc).__name__)
        self._stop, self._thread = stop, threading.Thread(target=run, name=f"swr-keeper-{self.name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._stop is not None:
            self._stop.set()
        self._stop = self._thread = None
