"""Incremental closed-bar cache for the live idea passes (ADR-10, WS-C timeliness).

A pass used to download each symbol's whole history on every cycle. The cache keeps closed bars per
(instrument token, interval) and asks Kite only for bars that can have closed since the last one; when no new bar
can have closed yet it asks for nothing. Bars are final once closed, so merging by open time is idempotent.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from orchestrator.ideas.series import Bar

INTERVAL_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "60m": 60}


class BarCache:
    def __init__(self) -> None:
        self._since: dict[tuple[int, str], datetime] = {}
        self._bars: dict[tuple[int, str], dict[datetime, Bar]] = {}

    def clear(self) -> None:
        self._since.clear()
        self._bars.clear()

    def bars(self, token: int, interval: str, start: datetime) -> list[Bar]:
        rows = self._bars.get((token, interval)) or {}
        return [b for ts, b in sorted(rows.items()) if ts >= start]

    def fetch_window(self, token: int, interval: str, start: datetime, now: datetime) -> tuple[datetime, datetime] | None:
        """(from, to) still worth requesting, or None when no new bar can have closed since the cached ones."""
        key = (token, interval)
        step = timedelta(minutes=INTERVAL_MINUTES[interval])
        rows = self._bars.get(key)
        if rows and self._since.get(key, start) <= start:
            last = max(rows)
            if now < last + 2 * step:
                return None
            return last + step, now
        return start, now

    def merge(self, token: int, interval: str, start: datetime, fresh: list[Bar], replace: bool) -> None:
        key = (token, interval)
        if replace or key not in self._bars:
            self._bars[key] = {}
            self._since[key] = start
        rows = self._bars[key]
        for bar in fresh:
            rows[bar.ts] = bar
        horizon = min(self._since[key], start)
        for ts in [t for t in rows if t < horizon]:
            del rows[ts]

    def stats(self) -> dict:
        return {"series": len(self._bars), "bars": sum(len(v) for v in self._bars.values())}
