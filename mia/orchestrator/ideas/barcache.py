"""Incremental closed-bar cache for the live idea passes (ADR-10, WS-C timeliness).

A pass used to download each symbol's whole history on every cycle. The cache keeps closed bars per
(instrument token, interval) and asks Kite only for bars that can have closed since the last one; when no new bar
can have closed yet it asks for nothing. Bars are final once closed, so merging by open time is idempotent.

T-1313: a window ends at the last COMPLETED bar (``to`` = that bar's open + bar - 1 s), never at 'now'. The forming
bar was always discarded here (only closed bars are merged), so the bars and the moment a new bar is asked for are
unchanged; what changes is that the window holds no forming bar, so market-data's candle cache can store it and every
caller asking the same window shares one Kite call. The forming bar's price comes from live ticks / quotes.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timedelta

from orchestrator.ideas.series import IST, Bar

INTERVAL_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "60m": 60}
_LAST_SECOND = timedelta(seconds=1)


def last_completed_open(interval: str, now: datetime) -> datetime:
    """Open (IST) of the last bar of ``interval`` that has closed by ``now``. Kite's intraday bars open on a grid
    anchored at 09:15 IST (60m bars at 09:15, 10:15, ...), so the bar holding ``now`` opens at ``now`` aligned down to
    that grid and the one before it is the last closed bar. A naive ``now`` is read as IST."""
    local = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    step = timedelta(minutes=INTERVAL_MINUTES[interval])
    anchor = local.replace(hour=9, minute=15, second=0, microsecond=0)
    return anchor + step * ((local - anchor) // step) - step


def completed_end(interval: str, now: datetime) -> datetime:
    """The ``to`` of a window that holds every bar closed by ``now`` and never the forming one: the last closed bar's
    open + bar - 1 s (Kite takes whole seconds). Strictly inside that bar, so it selects the same bars whether the
    history API treats ``to`` as inclusive or exclusive."""
    return last_completed_open(interval, now) + timedelta(minutes=INTERVAL_MINUTES[interval]) - _LAST_SECOND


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
        """(from, to) still worth requesting, or None when no new bar can have closed since the cached ones. ``to`` is
        ``completed_end`` (T-1313): the window ends inside the last closed bar, so it never holds the forming bar."""
        key = (token, interval)
        step = timedelta(minutes=INTERVAL_MINUTES[interval])
        closed = last_completed_open(interval, now)
        end = closed + step - _LAST_SECOND
        rows = self._bars.get(key)
        if rows and self._since.get(key, start) <= start:
            last = self._keys[key][-1]
            if last + step > closed:          # the bar after the last cached one has not closed yet
                return None
            return last + step, end
        if end < start:                       # no bar of the window has closed yet (first bar still forming)
            return None
        return start, end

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
