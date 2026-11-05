"""The server's one bounded key -> value memo (T-2996, 6 Nov 2026).

Per-symbol caches (market_data_service's analysis results, holding_analysis_service's fundamentals) were plain dicts
that only ever grew: every symbol a scan or a page ever asked for stayed in memory for the life of the process (broker
grew ~60 MB/h in session, 6 Nov audit F9). Here an entry older than ``max_age_s`` is dropped when it is read or when
any entry is written, and the cache holds at most ``max_keys`` entries, dropping the least recently USED one (a read
moves its key to the newest end). Each entry keeps the clock time it was stored, so a caller can apply its own
freshness rule (e.g. market-data's off-market hold) on top of the hard age limit. Thread safe.

For a value that needs a loader with stale-while-revalidate, use ``src.core.swr.SWRCache`` instead.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Callable, Generic, Hashable, TypeVar

V = TypeVar("V")


class BoundedCache(Generic[V]):
    def __init__(self, max_keys: int, max_age_s: float, clock: Callable[[], float] = time.time) -> None:
        if max_keys < 1 or max_age_s <= 0:
            raise ValueError("max_keys must be >= 1 and max_age_s > 0")
        self.max_keys, self.max_age_s, self._clock = max_keys, max_age_s, clock
        self._entries: OrderedDict[Hashable, tuple[float, V]] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def get(self, key: Hashable) -> tuple[float, V] | None:
        """(stored_at, value) for ``key``, marked most recently used; None when absent or past ``max_age_s``."""
        now = self._clock()
        with self._lock:
            hit = self._entries.get(key)
            if hit is None:
                return None
            if now - hit[0] > self.max_age_s:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return hit

    def put(self, key: Hashable, value: V, at: float | None = None) -> None:
        """Store ``value`` (stored at ``at``, default now); drops aged entries, then the least recently used ones."""
        now = self._clock()
        with self._lock:
            self._entries[key] = (now if at is None else at, value)
            self._entries.move_to_end(key)
            for old in [k for k, (stored, _) in self._entries.items() if now - stored > self.max_age_s]:
                del self._entries[old]
            while len(self._entries) > self.max_keys:
                self._entries.popitem(last=False)
