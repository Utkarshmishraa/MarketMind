"""Incremental closed-bar cache for the live idea passes (ADR-10, WS-C timeliness).

A pass used to download each symbol's whole history on every cycle. The cache keeps closed bars per
(instrument token, interval) and asks Kite only for bars that can have closed since the last one; when no new bar
can have closed yet it asks for nothing. Bars are final once closed, so merging by open time is idempotent.

T-1313: a window ends at the last COMPLETED bar (``to`` = that bar's open + bar - 1 s), never at 'now'. The forming
bar was always discarded here (only closed bars are merged), so the bars and the moment a new bar is asked for are
unchanged; what changes is that the window holds no forming bar, so market-data's candle cache can store it and every
caller asking the same window shares one Kite call. The forming bar's price comes from live ticks / quotes.

T-1429: the day's cache also lives on disk (``BarCacheStore``), so a decisions restart starts warm. Live 23 Oct 2026
(after-close backup of the observability events): every one of the 7 in-session restarts emptied the cache and the
passes re-asked Kite for every series from its start (21-day 15m, 7-day 5m, session 1m windows: ~200-1,400 calls per
restart, ~6,000 of the day's 36,000 orchestrator history calls); those multi-day windows cannot come from the signal
engine (it holds ~1.3 sessions of 1m bars), and with the staged lane's urgent contract polls taking ~70 % of the history
limiter the warm-up took ~40 minutes, during which the slow option lane reached only part of its candidates (84 of 176
at 13:36). The store keeps exactly what the cache merged (closed bars are final; the merges are written in order and a
failed write is retried first, so the file always holds an earlier state of this cache, never one with a hole), for
one trading day only (a file of another day is wiped: Kite re-adjusts history on an ex-date, T-498).
"""
from __future__ import annotations

import threading
from bisect import bisect_left
from datetime import date, datetime, timedelta
from pathlib import Path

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
    def __init__(self, record: bool = False) -> None:
        self._since: dict[tuple[int, str], datetime] = {}
        self._bars: dict[tuple[int, str], dict[datetime, Bar]] = {}
        self._keys: dict[tuple[int, str], list[datetime]] = {}    # T-1194: each series' open times, kept sorted on merge
        # T-1429: merges not yet written to disk; kept only when a store drains them (``record``), never in memory-only
        # use (tests, replay, persistence off), where nothing would ever take them
        self.record = record
        self._ops: list[tuple[int, str, datetime, bool, list[Bar]]] = []

    def clear(self) -> None:
        self._since.clear()
        self._bars.clear()
        self._keys.clear()
        self._ops.clear()

    def take_pending(self) -> list[tuple[int, str, datetime, bool, list[Bar]]]:
        """T-1429: the merges since the last call, in order: (token, interval, since, reset, bars)."""
        ops, self._ops = self._ops, []
        return ops

    def requeue(self, ops: list[tuple[int, str, datetime, bool, list[Bar]]]) -> None:
        """T-1429: a batch whose write failed goes back IN FRONT, so a later write can never skip it (no holes)."""
        self._ops[:0] = ops

    def install(self, series: dict[tuple[int, str], tuple[datetime, dict[datetime, Bar], list[datetime]]]
                ) -> tuple[int, int]:
        """T-1429: put restored series (``BarCacheStore.load``: key -> (since, bars by open time, sorted open times))
        into the cache; a series this process already holds is kept as it is. The structures are built by the loader
        (a worker thread), so this only assigns. Returns (series, bars) installed. Nothing is queued for writing."""
        count = bars = 0
        for key, (since, rows, keys) in series.items():
            if key in self._bars:
                continue
            self._since[key], self._bars[key], self._keys[key] = since, rows, keys
            count, bars = count + 1, bars + len(keys)
        return count, bars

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
        reset = replace or key not in self._bars
        if reset:
            self._bars[key] = {}
            self._keys[key] = []
            self._since[key] = start
        if self.record and (reset or fresh):
            self._ops.append((token, interval, self._since[key], reset, list(fresh)))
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


class BarCacheStore:
    """T-1429: one trading day of the decisions BarCache in a SQLite file of the decisions state folder.

    Connections go through the shared pool (``market_observability.sqlite_pool``, the one behind
    ``Repository.connect()``: WAL, synchronous=NORMAL, busy_timeout). Values are stored with no column affinity, so a
    bar reads back with exactly the Python types it was merged with (an int volume stays an int)."""

    SCHEMA = """
        CREATE TABLE IF NOT EXISTS bar_cache_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS bar_cache_series (token INTEGER NOT NULL, interval TEXT NOT NULL,
            since TEXT NOT NULL, PRIMARY KEY (token, interval)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS bar_cache_bars (token INTEGER NOT NULL, interval TEXT NOT NULL, ts TEXT NOT NULL,
            o, h, l, c, v, PRIMARY KEY (token, interval, ts)) WITHOUT ROWID;
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()     # the fast and the slow pass flush from worker threads

    def _connect(self):
        from market_observability.sqlite_pool import pooled_connection
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return pooled_connection(self.path, busy_ms=30000)

    @staticmethod
    def _stamp(ts: datetime) -> str:
        return ts.astimezone(IST).isoformat()   # one offset, so text order is time order

    def _day(self, conn, day: date) -> None:
        """Make the file today's: a file of another day (or none) is emptied and stamped ``day``."""
        conn.executescript(self.SCHEMA)
        row = conn.execute("SELECT value FROM bar_cache_meta WHERE key = 'day'").fetchone()
        if row is None or row[0] != day.isoformat():
            conn.execute("DELETE FROM bar_cache_bars")
            conn.execute("DELETE FROM bar_cache_series")
            conn.execute("INSERT OR REPLACE INTO bar_cache_meta (key, value) VALUES ('day', ?)", (day.isoformat(),))

    def load(self, day: date) -> dict[tuple[int, str], tuple[datetime, dict[datetime, Bar], list[datetime]]]:
        """The series stored for ``day``, ready for ``BarCache.install``: key -> (since, bars by open time, sorted
        open times). {} for a new day (the file is emptied)."""
        with self._lock, self._connect() as conn:
            self._day(conn, day)
            out = {(int(t), i): (datetime.fromisoformat(s).astimezone(IST), {}, [])
                   for t, i, s in conn.execute("SELECT token, interval, since FROM bar_cache_series")}
            for t, i, ts, o, h, l, c, v in conn.execute(
                    "SELECT token, interval, ts, o, h, l, c, v FROM bar_cache_bars ORDER BY token, interval, ts"):
                series = out.get((int(t), i))
                if series is None:
                    continue
                bar_ts = datetime.fromisoformat(ts).astimezone(IST)
                if bar_ts >= series[0]:
                    series[1][bar_ts] = Bar(bar_ts, o, h, l, c, v)
                    series[2].append(bar_ts)
            for _, _, keys in out.values():
                keys.sort()                             # already in order (one offset): a linear check
            return out

    def write(self, day: date, ops: list[tuple[int, str, datetime, bool, list[Bar]]]) -> int:
        """Apply merges in order in ONE transaction (all or nothing). Returns the bars written."""
        written = 0
        with self._lock, self._connect() as conn:
            self._day(conn, day)
            for token, interval, since, reset, bars in ops:
                if reset:
                    conn.execute("DELETE FROM bar_cache_bars WHERE token = ? AND interval = ?", (token, interval))
                    conn.execute("INSERT OR REPLACE INTO bar_cache_series (token, interval, since) VALUES (?, ?, ?)",
                                 (token, interval, self._stamp(since)))
                if bars:
                    conn.executemany(
                        "INSERT OR REPLACE INTO bar_cache_bars (token, interval, ts, o, h, l, c, v) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(token, interval, self._stamp(b.ts), b.open, b.high, b.low, b.close, b.volume) for b in bars])
                    written += len(bars)
        return written
