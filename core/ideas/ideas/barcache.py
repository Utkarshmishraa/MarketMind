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

T-1976 (live 26 Oct: decisions' candle reads kept Kite history at the 150/min limiter target all session): the next
window started at the last CACHED bar, so a series whose newest bars do not exist (an option contract or stock with no
trade in those minutes, Kite returns no bar for them) or that has no bar at all today asked Kite for the same closed,
already-answered range again on every pass, the empty series from the window start each time; and after the close
the bar grid kept advancing, so every series was asked for bars that cannot exist. Now each series also keeps
``answered``: the open of the first bar not yet known, advanced after a successful read over the bars that were
COMPLETE when it was asked for (ended ``ANSWERED_GRACE`` before the read; market-data stores a bar as completed by the
same margin), so a closed bar is asked for once, present or absent; an identical window asked again at the same pass
time is not sent twice; and no bar is asked for after the last one the session owner (``shared.session.quiet_since``)
says can exist. A forming or just-closed bar is still asked for again, exactly as before.
"""
from __future__ import annotations

import threading
import zlib
from bisect import bisect_left
from datetime import date, datetime, timedelta
from pathlib import Path

import shared.session
from shared.contracts import engine_bars
from shared.contracts.kite_history import HISTORY_COMPLETE_GRACE_SECONDS
from shared.session import IST
from shared.contracts.bar import Bar, untrack

INTERVAL_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "60m": 60}
_LAST_SECOND = timedelta(seconds=1)
# T-1976: a bar counts as answered by a read made at least this long after its end. T-2166: the one value market-data's
# day pieces also use before storing a bar as completed (shared.contracts.kite_history, UNCALIBRATED; was a 10 s copy)
ANSWERED_GRACE = timedelta(seconds=HISTORY_COMPLETE_GRACE_SECONDS)


def _bar_of(interval: str, at: datetime) -> tuple[datetime, datetime | None, timedelta]:
    """(``at`` in IST, the open of the ``interval`` bar holding it, the bar length); a naive ``at`` is IST. T-3149: the grid
    counts from the day's real open, None when the day's times are not known; T-3248: that grid is the one owner's
    (engine_bars.bucket_open, KNOWN_SESSION)."""
    local = at.astimezone(IST) if at.tzinfo else at.replace(tzinfo=IST)
    minutes = INTERVAL_MINUTES[interval]
    return local, engine_bars.bucket_open(local, minutes, engine_bars.KNOWN_SESSION), timedelta(minutes=minutes)


def last_completed_open(interval: str, now: datetime) -> datetime:
    """Open (IST) of the last bar of ``interval`` that has closed by ``now``, on the day's grid: the bar holding ``now``
    opens at ``now`` aligned down to the anchor (09:15 on a regular day: 60m bars at 09:15, 10:15, ...; Muhurat 8 Nov 2026:
    14:20, 15:20) and the one before it is the last closed bar. A naive ``now`` is read as IST. What Kite sends for a
    special session is kept as sent (bars are judged closed on their own open: is_closed); these only bound what is
    asked. T-3149: on a day of unknown times no bar of that day counts as closed (the window ends before the day)."""
    local, opened, step = _bar_of(interval, now)
    if opened is None:
        return local.replace(hour=0, minute=0, second=0, microsecond=0) - step
    return opened - step


def completed_end(interval: str, now: datetime) -> datetime:
    """The ``to`` of a window that holds every bar closed by ``now`` and never the forming one: the last closed bar's
    open + bar - 1 s (Kite takes whole seconds). Strictly inside that bar, so it selects the same bars whether the
    history API treats ``to`` as inclusive or exclusive."""
    return last_completed_open(interval, now) + timedelta(minutes=INTERVAL_MINUTES[interval]) - _LAST_SECOND


def first_open_from(interval: str, at: datetime) -> datetime:
    """Open (IST) of the first bar of ``interval`` that opens at or after ``at`` (the grid of ``last_completed_open``).
    A naive ``at`` is read as IST. A day of unknown times has no grid: ``at`` itself."""
    local, opened, step = _bar_of(interval, at)
    return local if opened is None or opened == local else opened + step


async def read_closed(read, token: int, interval: str, start: datetime, now: datetime) -> list:
    """T-1976: the CLOSED bars of [start, now] through ``read(token, interval, from, to)`` (the one bar path), for a
    display read (Desk chart, idea review) whose ``start`` is any instant (now - 20 days, an entry time). Live 26 Oct:
    such a window (``from`` inside a bar, ``to`` = now) has edges market-data cannot split into its day pieces, so it
    was an exact window that is never stored (it holds the forming bar) and every read was a whole multi-day Kite call
    (the Desk chart polls every 30 s). The window now starts at the first bar opening at or after ``start`` and ends inside
    the last closed bar (``completed_end``): the same bars (a bar is in when it opens at or after ``start``; the forming
    bar was always dropped by these readers), and market-data serves every bar it holds, asking Kite only for new ones.
    Intervals off the intraday grid (``day``) keep the window as asked. No closed bar in the window: [] with no read."""
    if interval not in INTERVAL_MINUTES:
        return await read(token, interval, start, now)
    first, end = first_open_from(interval, start), completed_end(interval, now)
    if end < first:
        return []
    return await read(token, interval, first, end)


_QUIET_MEMO: list[tuple[datetime, tuple]] = []   # (now, its session answers): a pass asks with one ``now``


def _session_times(now: datetime) -> tuple[datetime | None, datetime | None, datetime | None]:
    """(``shared.session.quiet_since(now)``, today's first continuous open, the previous session's close) once per
    pass time (``load()`` reads the schedule file on every call). The open is the earlier of the cash and F&O opens;
    the previous close is ``quiet_since`` at today's midnight (the one quiet rule: the F&O close of the last session
    before today). Either is None when the calendar cannot say (not a verified session day, no era)."""
    if _QUIET_MEMO and _QUIET_MEMO[0][0] == now:
        return _QUIET_MEMO[0][1]
    local = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    quiet = shared.session.quiet_since(local)
    opens = [t for t in (shared.session.session_open_at(local.date(), segment) for segment in ("CM_CAS", "FO"))
             if t is not None]
    first_open = min(opens) if opens else None
    previous_close = (shared.session.quiet_since(local.replace(hour=0, minute=0, second=0, microsecond=0))
                      if first_open is not None else None)
    answer = (quiet, first_open, previous_close)
    _QUIET_MEMO[:] = [(now, answer)]
    return answer


def last_possible_open(interval: str, now: datetime) -> datetime:
    """T-1976: open (IST) of the last bar of ``interval`` that can have closed by ``now``: the last completed bar in
    session; off-market (``shared.session.quiet_since``: the close that began the quiet spell) the last bar closed by
    that close, since no bar opens after it until the next pre-open. While the calendar cannot say (None) the in-session
    rule applies: asking is the fail-closed side (never a missing bar).
    T-2189 (live 29 Oct 09:15-09:30: market-data history p95 12.6 s, 149 Kite history calls in the minute after the
    open): in the pre-open and until today's first bar has closed, the grid's "last completed" bar opens BEFORE today's
    continuous open (09:00 for 15m at 09:15:05), a bar that cannot exist. Every cold series of the day's first pass
    (the cache starts empty each day: 765 series today) then asked [window start, 09:14:59], and market-data, holding
    every earlier day, still asked Kite for today's empty pre-open part, one call per series for no bar, and each such
    series asked again once its first real bar closed. Now the last bar that can exist there is the previous session's
    last bar (``quiet_since`` at today's midnight), so that first read is served from the held days and the first Kite
    read of today asks for today's first real bar. The same bars either way (no bar opens before the open)."""
    closed = last_completed_open(interval, now)
    quiet, first_open, previous_close = _session_times(now)
    if quiet is None:
        if first_open is not None and previous_close is not None and closed < first_open:
            return min(closed, last_completed_open(interval, previous_close))
        return closed
    return min(closed, last_completed_open(interval, quiet))


# T-3441 (12 Nov 09:15 open, HTTP 429; 29 Oct: 149 Kite history calls in the first minute): the day's first pass reads
# every series (~765) from an empty cache at the open, and every series asks again the moment its first bar closes, all
# in the same second. Those reads are held a fixed share of OPEN_STAGGER_S per series (by a hash of token and interval,
# the same on every pass and in every process), so the burst reaches the limiter spread over a few seconds instead of at
# once. Only within OPEN_STAGGER_WINDOW after today's continuous open and after the close of today's first bar of the
# interval (both from the session owner, shared.session); every other read is never held. ARCHITECT choices
# (UNCALIBRATED spacing, not Kite rules).
OPEN_STAGGER_S = 3.0
OPEN_STAGGER_WINDOW = timedelta(seconds=60)


def open_stagger(token: int, interval: str, now: datetime) -> float:
    """Seconds a read of (``token``, ``interval``) made at pass time ``now`` is held (T-3441): its fixed share of
    OPEN_STAGGER_S within OPEN_STAGGER_WINDOW after today's first continuous open or the close of today's first
    ``interval`` bar, else 0. 0 when the session owner does not know today's open (fail open: never a held read)."""
    if interval not in INTERVAL_MINUTES:
        return 0.0
    _, first_open, _ = _session_times(now)
    if first_open is None:
        return 0.0
    local = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
    first_close = first_open + timedelta(minutes=INTERVAL_MINUTES[interval])
    if not any(anchor <= local < anchor + OPEN_STAGGER_WINDOW for anchor in (first_open, first_close)):
        return 0.0
    share = zlib.crc32(f"{token}:{interval}".encode()) / 0x100000000   # [0, 1), stable across runs and processes
    return round(share * OPEN_STAGGER_S, 3)


class BarCache:
    def __init__(self, record: bool = False) -> None:
        self._since: dict[tuple[int, str], datetime] = {}
        self._bars: dict[tuple[int, str], dict[datetime, Bar]] = {}
        self._keys: dict[tuple[int, str], list[datetime]] = {}    # T-1194: each series' open times, kept sorted on merge
        # T-1976: per series, the open of the first bar not yet known (every earlier bar was answered by a read made
        # after it completed, present or absent), and the (window end, pass time) of the last answered read
        self._answered: dict[tuple[int, str], datetime] = {}
        self._polled: dict[tuple[int, str], tuple[datetime, datetime]] = {}
        # T-1429: merges not yet written to disk; kept only when a store drains them (``record``), never in memory-only
        # use (tests, replay, persistence off), where nothing would ever take them
        self.record = record
        self._ops: list[tuple[int, str, datetime, bool, list[Bar]]] = []

    def clear(self) -> None:
        self._since.clear()
        self._bars.clear()
        self._keys.clear()
        self._answered.clear()
        self._polled.clear()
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

    def held(self, token: int, interval: str, start: datetime, now: datetime
             ) -> tuple[list[Bar], datetime, int] | None:
        """T-2267: what a display read (the idea review) can take from this cache without a Kite call: (closed bars
        from ``start``, the open of the first bar not yet known = "bars as of", how many bars that can have closed by
        ``now`` are not in yet). 0 missing = exactly the bars a fresh read would return (every closed bar of the
        window is known, present or absent). None when this cache does not hold the series from ``start`` (the caller
        reads history as before). Reads only; never changes what a pass asks Kite for."""
        key = (token, interval)
        if key not in self._since or self._since[key] > start:
            return None
        step = timedelta(minutes=INTERVAL_MINUTES[interval])
        known = [self._keys[key][-1] + step] if self._bars.get(key) else []
        if key in self._answered:
            known.append(self._answered[key])
        if not known:
            return None
        first = max(known)
        closed = last_possible_open(interval, now)
        missing = 0 if first > closed else (closed - first) // step + 1
        return self.bars(token, interval, start), first, missing

    def fetch_window(self, token: int, interval: str, start: datetime, now: datetime) -> tuple[datetime, datetime] | None:
        """(from, to) still worth requesting, or None when no new bar can have closed since the known ones. ``to`` is
        ``completed_end`` (T-1313): the window ends inside the last closed bar, so it never holds the forming bar.
        T-1976: ``from`` is the first bar not yet known (after the last cached bar AND after the bars already answered
        as absent), and no window reaches past the last bar that can exist (off-market: the session's last bar)."""
        key = (token, interval)
        step = timedelta(minutes=INTERVAL_MINUTES[interval])
        closed = last_possible_open(interval, now)
        end = closed + step - _LAST_SECOND
        rows = self._bars.get(key)
        if key in self._since and self._since[key] <= start:
            known = [self._keys[key][-1] + step] if rows else []
            if key in self._answered:
                known.append(self._answered[key])
            if known:
                first = max(known)
                if first > closed:            # the bar after the known ones has not closed yet (or cannot exist)
                    return None
                if self._polled.get(key) == (end, now):
                    return None               # this very window was answered at this very pass time
                return first, end
        if end < start:                       # no bar of the window has closed yet (first bar still forming)
            return None
        return start, end

    def answered(self, token: int, interval: str, start: datetime, window: tuple[datetime, datetime],
                 now: datetime, sent_at: datetime | None = None) -> None:
        """T-1976: a read of ``window`` made at pass time ``now`` succeeded (its bars are merged). Every bar of the
        window that had ended ``ANSWERED_GRACE`` before the read is known from now on, present or absent.
        T-2166: ``sent_at`` = when the read was actually sent (its history-limiter grant; None: not known, e.g. an
        engine or sandbox answer), used instead of the pass time when later. A pass starts ``bar_settle_s`` (5 s) after
        the close but is limiter-bound, so most of its reads are sent after the complete margin; counting them from the
        pass start kept the just-closed bar unanswered and a series with no trade in it asked Kite for it again on the
        next pass. Never earlier than market-data's own rule: it stores a bar as complete by the time its Kite answer
        arrived (history_days._store), which is after the read was sent."""
        key = (token, interval)
        if key not in self._since or self._since[key] > start:
            return
        step = timedelta(minutes=INTERVAL_MINUTES[interval])
        read = sent_at if sent_at is not None and sent_at > now else now
        local = read.astimezone(IST) if read.tzinfo else read.replace(tzinfo=IST)
        complete = last_completed_open(interval, local - ANSWERED_GRACE) + step   # first bar not complete at ``now``
        through = min(window[1] + _LAST_SECOND, complete)
        if through > window[0]:
            self._answered[key] = max(self._answered.get(key, through), through)
        self._polled[key] = (window[1], now)

    def merge(self, token: int, interval: str, start: datetime, fresh: list[Bar], replace: bool) -> None:
        key = (token, interval)
        reset = replace or key not in self._bars
        if reset:
            self._bars[key] = {}
            self._keys[key] = []
            self._since[key] = start
            self._answered.pop(key, None)
            self._polled.pop(key, None)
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
        untrack(fresh)                   # T-2917: the day's rows are never walked by the collector (shared.contracts.bar.untrack)
        cut = bisect_left(keys, min(self._since[key], start))
        for ts in keys[:cut]:
            del rows[ts]
        del keys[:cut]

    def stats(self) -> dict:
        return {"series": len(self._bars), "bars": sum(len(v) for v in self._bars.values())}


class BarCacheStore:
    """T-1429: one trading day of the decisions BarCache in a SQLite file of the decisions state folder.

    Connections go through the shared pool (``shared.observability.sqlite_pool``, the one behind
    ``Repository.connect()``: WAL, synchronous=NORMAL, busy_timeout). Values are stored with no column affinity, so a
    bar reads back with exactly the Python types it was merged with (an int volume stays an int)."""

    SCHEMA = """
        CREATE TABLE IF NOT EXISTS bar_cache_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS bar_cache_series (token INTEGER NOT NULL, interval TEXT NOT NULL,
            since TEXT NOT NULL, PRIMARY KEY (token, interval)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS bar_cache_bars (token INTEGER NOT NULL, interval TEXT NOT NULL, ts TEXT NOT NULL,
            o, h, l, c, v, PRIMARY KEY (token, interval, ts)) WITHOUT ROWID;
    """

    LOAD_SERIES_PER_READ = 64   # T-2803: ~20 reads for a full day's cache, each a few MB of JSON (bounded memory)

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()     # the fast and the slow pass flush from worker threads

    def _connect(self):
        from shared.observability.sqlite_pool import pooled_connection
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
        open times). {} for a new day (the file is emptied).

        T-2803: the bars come back LOAD_SERIES_PER_READ series at a time, each read ONE sqlite3 step
        (``ideas.sqlite_rows.tuples_at_once``), not one step per bar: CPython's sqlite3 hands the GIL over around every
        step and waits up to the switch interval to take it back while another thread runs Python, so the 4 Nov
        after-close restore (1,174 series, 431k bars) took 170 s beside one busy thread (1.6 s alone). Same values and
        types (a REAL travels as 17-digit text and is read back exactly; integers and text as stored)."""
        from ideas.sqlite_rows import tuples_at_once
        with self._lock, self._connect() as conn:
            self._day(conn, day)
            stored = tuples_at_once(conn, "bar_cache_series", ("token", "interval", "since"), order="token, interval")
            out = {(int(t), i): (datetime.fromisoformat(s).astimezone(IST), {}, []) for t, i, s in stored}
            for n in range(0, len(stored), self.LOAD_SERIES_PER_READ):
                lo, hi = stored[n], stored[min(n + self.LOAD_SERIES_PER_READ, len(stored)) - 1]
                for t, i, ts, o, h, l, c, v in tuples_at_once(
                        conn, "bar_cache_bars", ("token", "interval", "ts", "o", "h", "l", "c", "v"),
                        where="(token, interval) >= (?, ?) AND (token, interval) <= (?, ?)", order="token, interval, ts",
                        params=(lo[0], lo[1], hi[0], hi[1])):
                    series = out.get((int(t), i))
                    if series is None:
                        continue
                    bar_ts = datetime.fromisoformat(ts).astimezone(IST)
                    if bar_ts >= series[0]:
                        series[1][bar_ts] = Bar(bar_ts, o, h, l, c, v)
                        series[2].append(bar_ts)
            for _, rows, keys in out.values():
                keys.sort()                             # already in order (one offset): a linear check
                untrack(rows.values())                  # T-2917: restored rows are untracked like merged ones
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
