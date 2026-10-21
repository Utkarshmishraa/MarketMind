"""Incremental closed-bar cache for the live idea passes (ADR-10, WS-C timeliness).

A pass used to download each symbol's whole history on every cycle. The cache keeps closed bars per
(instrument token, interval) and asks Kite only for bars that can have closed since the last one; when no new bar
can have closed yet it asks for nothing. Bars are final once closed, so merging by open time is idempotent.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timedelta

from orchestrator.ideas.series import Bar

INTERVAL_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "60m": 60}


class BarCache:
    def __init__(self) -> None:
        self._since: dict[tuple[int, str], datetime] = {}
        self._bars: dict[tuple[int, str], dict[datetime, Bar]] = {}
        self._keys: dict[tuple[int, str], list[datetime]] = {}    # T-1194: each series' open times, kept sorted on merge

    def clear(self) -> None:
        self._since.clear()
        self._bars.clear()
        self._keys.clear()

    def bars(self, token: int, interval: str, start: datetime) -> list[Bar]:
        rows, keys = self._bars.get((token, interval)), self._keys.get((token, interval))
        if not rows:
            return []
        return [rows[ts] for ts in keys[bisect_left(keys, start):]]   # no re-sort of the whole series per read

    def fetch_window(self, token: int, interval: str, start: datetime, now: datetime) -> tuple[datetime, datetime] | None:
        """(from, to) still worth requesting, or None when no new bar can have closed since the cached ones."""
        key = (token, interval)
        step = timedelta(minutes=INTERVAL_MINUTES[interval])
        rows = self._bars.get(key)
        if rows and self._since.get(key, start) <= start:
            last = self._keys[key][-1]
            if now < last + 2 * step:
                return None
            return last + step, now
        return start, now

    def merge(self, token: int, interval: str, start: datetime, fresh: list[Bar], replace: bool) -> None:
        key = (token, interval)
        if replace or key not in self._bars:
            self._bars[key] = {}
            self._keys[key] = []
            self._since[key] = start
        rows, keys = self._bars[key], self._keys[key]
        unsorted = False
        for bar in fresh:
            if bar.ts not in rows:
                unsorted = unsorted or (bool(keys) and bar.ts < keys[-1])
                keys.append(bar.ts)
            rows[bar.ts] = bar
        if unsorted:                     # rare (Kite returns bars in order): one sort here, never on a read
            keys.sort()
        cut = bisect_left(keys, min(self._since[key], start))
        for ts in keys[:cut]:
            del rows[ts]
        del keys[:cut]

    def stats(self) -> dict:
        return {"series": len(self._bars), "bars": sum(len(v) for v in self._bars.values())}
