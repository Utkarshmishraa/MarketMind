"""Kite history held by (instrument token, interval, trading day) pieces (T-1520; replaces T-1173's window cache).

The market-data service is the one Kite history gateway. Before this module every distinct window (from, to) was its
own cache key, so a 21-day read after a restart, a 5-day warm-up and a one-bar incremental read of the same token never
shared anything (22 Oct live: 5,723 misses, 0 hits). Now:

- A window is split into day pieces. A piece knows the bars of one IST day for a contiguous range ``[lo, hi]`` of bar
  OPEN times. A completed day is immutable: once held it is never fetched again. Today's piece holds COMPLETED bars
  only (a bar counts as completed ``HISTORY_COMPLETE_GRACE_SECONDS`` after its end: shared.contracts.kite_history, the
  one value shared with the decisions bar cache and slow pass, T-2166); the forming bar is passed to the caller
  and never stored.
- A request asks Kite only for what is not held: ONE call from the first to the last missing point (held days before
  and after it are not asked again; a held day between two holes is re-read by that same call rather than costing a
  second call). A window wholly held makes no Kite call. Overlapping windows of different callers therefore reuse
  every day already held.
- Kite is never sent a wider range than the caller asked for (the per-interval range limits are not in the Kite docs:
  https://kite.trade/docs/connect/v3/historical/ retrieved 2026-10-23), so a missing range always starts at the caller's
  ``from`` or at a bar open the cache already reached.
- Identical (or contained) misses in flight share ONE Kite call: a request whose missing range lies inside a range
  already being fetched waits for that call (single flight, ``coalesced``); a caller that goes away does not cancel it.
  T-3289: only a call queued in the reader's Kite lane or a higher one is joined (``lane_rank``): a page read never
  waits on a queued bulk fetch.
- Recent bars of today are re-checked: bars that ended less than ``TODAY_TTL_SECONDS`` before they were fetched are
  served for ``TODAY_TTL_SECONDS`` and then fetched again (the T-1173 late-correction bound, kept), older ones stay.
- Errors are never stored. An empty answer is stored for an instrument already known to have bars (a holiday or
  the empty tail after the close). For a token never seen with bars (an option that did not trade), owner 16 Nov 2026:
  the whole days the empty answer covered that are final and SETTLED (shared.contracts.history_gaps: the one "what is
  still missing" rule; asked from the next morning on) are recorded in the ``history_asked`` table with the instant
  asked, never trimmed: the first empty answer provisionally (asked again after ``TODAY_TTL_SECONDS``, also after a
  restart), the second, on a later read, for good; an empty answer of the same evening or night is not recorded and
  is asked again. An EMPTY day-candle piece of the previous session (shared.session.previous_session) of a token
  known to have bars is never final: it is served for ``TODAY_TTL_SECONDS`` and then asked again (live 5 Nov: Kite
  answered the 4 Nov day candle with nothing after midnight, held for good before), and an empty answer never
  replaces a day candle already held (that candle is served for ``TODAY_TTL_SECONDS``, then asked again).
- Pieces are kept on disk in ``history_days.sqlite3`` (SQLite through the shared pool: WAL + busy_timeout), bounded by
  ``INSIGHT_HISTORY_DAYS_MAX_MB`` (least recently used first), and in memory up to ``MAX_MEMORY_CANDLES`` rows. A
  restart reads held days back from disk instead of asking Kite. Owner 16 Nov 2026 (audit 17 Nov, offender 2: on Sat
  14 Nov one orchestrator minute series was asked of Kite 54 times while a replay-lab backfill ran): a piece served
  from memory never moved its disk ``used_at``, so the hot set aged on disk and a backfill's pieces evicted it first.
  Every read now records its pieces as used (in memory, written in batches of ``TOUCH_BATCH`` on the writer thread,
  and always before a save that may trim: no write per read), and a batch caller's pieces live in a disk budget of
  their own (``BATCH_DISK_SHARE`` of the bound, least recently used first; read by another caller they join the
  main set), so a backfill evicts its own pieces before any other.
- Off-market (T-1716) no bar can open between the close that began the current quiet spell and the day's first
  continuous open (``shared.session.no_bar_since``; None in session or on an unverified day). A window reaching past
  the last bar that can exist is cut there before anything else, so it is held once that bar is held: the empty rest is
  never asked of Kite, and the read's outcome says ``hit_closed``. Live Sat 24 Oct: every chart tail read (``to`` = now)
  asked Kite again for the weekend's empty minutes (server-chart p50 ~0.4 s). T-3033 (live 6 Nov, 09:00-09:15: p95
  929 ms, nearly all of it waiting for a Kite slot): the rule stopped at the pre-open though the first bar opens only
  at the open; and a ``to`` on a grid bar (a 09:10:00 poll) was an exact window, a Kite call each time.
- Windows whose edges are ambiguous for Kite (a ``to`` exactly on a bar open, an intraday ``from`` inside a bar, a day
  ``from``/``to`` not at midnight / end of day) are not split: they keep exact-window behaviour (T-1173 rules: stored
  only once settled, single flight per identical window), counted as ``exact_window``.

Counters (requests, Kite calls, day-piece hits, merged requests, ...) are on market-data ``/health`` ->
``historical_cache``, per caller too (T-1313). The cache's counts are LOGICAL (``CALLER_COUNTS``: reads and what the
cache decided; ``upstream_calls`` = reads it sent upstream). Kite HTTP calls are counted only where they are sent
(market_data.kite ``kite_http``), and /health shows them beside each caller's row as ``kite_http``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import threading
import time
import zlib
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, wait as futures_wait
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import shared.session
from shared.contracts import history_gaps
from shared.contracts.kite_history import (HISTORY_COMPLETE_GRACE_SECONDS, bar_step, candle_readjusted,  # T-2995: one grid
                                          last_bar_open, naive_ist, session_grid_check)
from shared.observability.packed_read import packed_rows

_log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
ONE_S = timedelta(seconds=1)


# A bar fetched less than this long after its end is served for this long, then re-read from Kite: the one settle value
# shared.session.BAR_SETTLE_SECONDS (UNCALIBRATED, the T-1173 bound), shared with the server chart's closed-market tail.
TODAY_TTL_SECONDS = shared.session.BAR_SETTLE_SECONDS
# Least recently used pieces leave memory first past this many held candles. T-4076 (18 Nov 2026): a held candle weighs
# ~380 bytes (tracemalloc, Python 3.11: Kite's JSON list, its parsed open, the piece's share; memory_budget), so the old
# 300,000 took ~120 MB, and every cap together with the baseline no longer fitted 85 % of the 640 MiB container
# (test_t4076_memory_budget). 200,000 (~80 MB) still holds ideas' ~750 names x their day pieces' hot set; an evicted
# piece is read back from disk unchanged. UNCALIBRATED technical bound, no trading value.
MAX_MEMORY_CANDLES = 200_000
MAX_EXACT_ENTRIES = 1024        # ambiguous-edge windows kept whole (T-1173 rules)
# Review 17 Nov (finding 6, second review A): an empty piece (a day Kite had nothing for) weighs no candle, so the
# candle bound never evicted it; EMPTY pieces are bounded by count (least recently stored first). Pieces with candles
# stay under the candle bound alone (ideas holds ~750 names x several hundred day pieces). UNCALIBRATED technical bound
# (~200 bytes per empty piece: ~20 MB at the bound), no trading value.
MAX_EMPTY_PIECES = 100_000
# Review 17 Nov (finding 5): a batch caller's exact windows (replay-lab, jobs, backtest; Test a day runs in session)
# are held in a small pool of their own, least recently used first, so they never push out an interactive reader's
# window. UNCALIBRATED technical bounds (~3.5 MB at ~353 bytes per candle).
MAX_BATCH_EXACT_ENTRIES = 256
MAX_BATCH_EXACT_CANDLES = 10_000
# Runtime review 4 Nov item 15 (market-data 610-623 MB of its 640 MB after the close on 3 and 4 Nov): the exact-window
# cache was bounded by entries only. The after-close history fetch (replay-lab: ~984 distinct day / 5-minute windows
# ending yesterday 16:00, never asked twice) filled it with ~1,000 windows of a few hundred candles each, kept for good
# (~353 bytes per held candle measured on Python 3.11). It is now also bounded by candles, least recently used first;
# an eviction only costs the next identical read a Kite call, so no answer changes. UNCALIBRATED (~35 MB).
MAX_EXACT_CANDLES = 100_000
# T-2983 (market-data +110-145 MB in the hour after the 16:00 after-close chain on 3, 4 and 5 Nov, 95-97 % of 640 MB):
# the chain's history jobs (minute history, session options, traded contracts, VIX, universe, option warm-up, backtest
# fetch) read thousands of (token, day) pieces ONCE each; every piece stayed in memory until the 300,000-candle bound
# (~106 MB at ~353 bytes per candle) was full, pushing out nothing useful. Pieces read for these batch callers (their
# X-MarketMind-Caller tags) are still stored on disk, but in memory they share a small pool of their own, least
# recently used first; a later read by any other caller moves the piece into the main pool. A batch read is never
# answered differently: an evicted piece is read back from disk. Batch lookups are not remembered in the 'looked up on
# disk' set either (it held up to 200,000 keys, ~25 MB). UNCALIBRATED technical bound (~7 MB), no trading value.
BATCH_CALLERS = frozenset({"replay-lab", "jobs", "backtest"})
MAX_BATCH_MEMORY_CANDLES = 20_000
# At most this many 'already looked up on disk' keys (token, interval, oi, day) are remembered; past it the set is
# emptied (a forgotten key only costs one disk read). T-4076: one key weighs ~374 bytes (tracemalloc, Python 3.11), so
# the old 200,000 held up to ~75 MB, the fourth largest share of the budget; 100,000 (~40 MB). UNCALIBRATED technical
# bound, no trading value.
MAX_LOADED_KEYS = 100_000
OUTCOME_WORD = {"hits": "hit", "coalesced": "coalesced", "misses": "miss"}   # T-1976: a read's upstream record
MAX_CALLERS = 32                # distinct caller tags counted separately (the rest count as "other")
# Owner review brief (Phase 4): what the cache decided, per caller. These are LOGICAL counts (reads and the cache's
# decisions); a read the cache sends upstream is ``upstream_calls`` and is NOT a Kite HTTP call. Real Kite HTTP calls are
# counted where the request is sent (market_data.kite: ``kite_http`` per caller, merged into ``by_caller`` on /health).
CALLER_COUNTS = ("requests", "hits", "misses", "coalesced", "upstream_calls", "day_piece_hits", "partial",
                 "stream_tails", "upstream_errors", "rechecks", "close_rereads", "empty_recorded", "empty_once")
DEFAULT_MAX_DISK_MB = 256.0     # INSIGHT_HISTORY_DAYS_MAX_MB; 23 Oct replay: ~1.6 MB per 94 session minutes of decisions reads

ROW_OVERHEAD_BYTES = 160        # key columns and SQLite row/index overhead, counted toward the disk bound
# T-3962 (live 19 Nov: the history cache file was 415 MB against its 256 MB bound): the bound counts the pieces' payload
# bytes, and an evicted piece's pages stayed in the file for good (SQLite never shrinks a file on DELETE; the touch
# updates rewrite whole rows, so freed pages pile up). The file now has auto_vacuum=INCREMENTAL
# (https://sqlite.org/pragma.html#pragma_auto_vacuum): free pages are handed back after an eviction, at most this many
# per write. A file made before this has auto_vacuum NONE, which only a VACUUM can change: it is converted ONCE, off
# market (HistoryDays.upkeep), when the disk has VACUUM_DISK_FACTOR times the file's size free. UNCALIBRATED technical
# bounds, no trading value.
INCREMENTAL_VACUUM = 2          # SQLite's value of PRAGMA auto_vacuum for INCREMENTAL
VACUUM_STEP_PAGES = 16_384      # free pages returned per write (64 MB at 4 KB pages)
VACUUM_KEEP_PAGES = 256         # free pages left for reuse (1 MB): below this nothing is returned
VACUUM_DISK_FACTOR = 3          # the one-time VACUUM needs its temporary copy and the log: this times the file free
# Owner 16 Nov 2026 (audit 17 Nov, offender 2): batch callers' pieces (BATCH_CALLERS) hold at most this share of the disk
# bound, least recently used first, before any other piece is evicted for them. Since T-3781 the batch tools ask whole
# days, so their pieces are stored: the backtest's night fetch alone re-reads ~8 days of ~750 names' 5-minute and ~225
# names' 1-minute bars (~1.1 M candles, tens of MB), the near-ATM band backfill of 14 Nov ~56,000 reads. UNCALIBRATED
# technical share (half of 256 MB), no trading value.
BATCH_DISK_SHARE = 0.5
# Used pieces are recorded in memory and written to disk (``used_at``) in batches of this many keys, and always before a
# save (which may trim). UNCALIBRATED technical bound: one small write per this many reads.
TOUCH_BATCH = 512
BAR_MINUTES = {"minute": 1, "3minute": 3, "5minute": 5, "10minute": 10, "15minute": 15, "30minute": 30,
               "60minute": 60}
INTERVALS = set(BAR_MINUTES) | {"day"}


def lane_rank(caller: str | None) -> int:
    """T-3289: the Kite lane of a reader's caller tag as a rank (0 = urgent, served first; kite_limiter.LANES). A reader
    joins an in-flight fetch only when that fetch queues in its lane or a higher one: the fetch's slot wait is its
    starter's lane, so a page read that joined a queued bulk fetch waited behind every bulk read (10 Nov 07:30: 1,552
    history reads in 15 min). Not joining costs one more Kite call in the one shared budget, for the few page reads."""
    import kite_limiter
    return kite_limiter.LANES.index(kite_limiter.lane_for(caller))


def bar_open(value) -> datetime:
    """A Kite candle timestamp as a naive IST datetime: ``2026-10-23T09:15:00+0530`` / ``+05:30`` / naive / epoch."""
    if isinstance(value, datetime):
        return naive_ist(value)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, IST).replace(tzinfo=None)
    text = str(value).strip().replace(" ", "T", 1)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if len(text) > 5 and text[-5] in "+-" and text[-3] != ":" and text[-4:].isdigit():
        text = text[:-2] + ":" + text[-2:]
    return naive_ist(datetime.fromisoformat(text))


def complete_through(interval: str, now: datetime, margin_s: float) -> datetime:
    """The latest instant T such that every bar opening at or before T ended ``margin_s`` before ``now``; T is a bar
    open minus one second, so the next missing range always starts on a bar open."""
    first_open = last_bar_open(interval, naive_ist(now) - bar_step(interval) - timedelta(seconds=margin_s)) + bar_step(interval)
    return first_open - ONE_S


def edges_are_clear(interval: str, start: datetime, end: datetime) -> bool:
    """True when Kite's answer for [start, end] is exactly 'every bar with start <= open <= end' whatever its edge
    rule: the ``from`` is a bar open (or before the session for intraday) and the ``to`` lies strictly inside a bar
    (or is a day's 23:59:59 for day bars)."""
    if interval == "day":
        return start.time() == datetime.min.time() and (end.hour, end.minute) == (23, 59)
    opened = last_bar_open(interval, start)
    pre_open = start.time() < shared.session.grid_open(start.date())
    return (pre_open or opened == start) and last_bar_open(interval, end) != end


class Piece:
    """The held bars of one (token, interval, oi, day) for open times in [lo, hi]."""
    __slots__ = ("lo", "hi", "settled", "fetched_at", "opens", "candles")

    def __init__(self, lo: datetime, hi: datetime, settled: datetime, fetched_at: float, candles: list,
                 opens: list | None = None):
        """``candles`` sorted by bar open; ``opens`` their parsed opens when the caller already has them (T-2273)."""
        self.lo, self.hi, self.settled, self.fetched_at = lo, hi, settled, fetched_at
        self.candles = candles
        self.opens = opens if opens is not None else [bar_open(c[0]) for c in candles]

    def reach(self, wall: float) -> datetime:
        """How far the piece may be served: ``hi`` while its recent bars are fresh, else the settled part only."""
        return self.hi if wall - self.fetched_at < TODAY_TTL_SECONDS else max(self.settled, self.lo - ONE_S)

    def _span(self, lo: datetime, hi: datetime) -> slice:
        # T-2273: the opens are sorted (Kite answers in time order; every piece is built sorted), so the bars of
        # [lo, hi] are one slice found by bisection instead of a test of every held bar on the event loop
        return slice(bisect_left(self.opens, lo), bisect_right(self.opens, hi))

    def between(self, lo: datetime, hi: datetime) -> list:
        return self.candles[self._span(lo, hi)]

    def segment(self, lo: datetime, hi: datetime) -> tuple[list, list]:
        """(opens, candles) of the bars of [lo, hi]: a reader that merges with a fetched range never re-parses them."""
        span = self._span(lo, hi)
        return self.opens[span], self.candles[span]

    def merge(self, lo: datetime, hi: datetime, settled: datetime, fetched_at: float, pairs: list) -> "Piece":
        """This piece with [lo, hi] replaced by a newer read (``pairs``: its sorted (open, candle)); a range that does
        not touch the held one replaces it."""
        if lo > self.hi + ONE_S or hi < self.lo - ONE_S:
            return Piece(lo, hi, settled, fetched_at, [c for _o, c in pairs], [o for o, _c in pairs])
        kept = [(o, c) for o, c in zip(self.opens, self.candles) if o < lo or o > hi]
        merged = sorted(kept + list(pairs), key=lambda p: p[0])
        # A bar is settled only when the read that holds it came TODAY_TTL_SECONDS after its end. Before, a tail read
        # moved ``settled`` up to its own clock and ``fetched_at`` forward, so bars read right after they closed were
        # marked settled without a re-read, and while tail reads kept coming the piece never went stale: the T-1173
        # late-correction re-read never ran. Now ``settled`` ends before the first bar still unsettled (kept from this
        # piece or new in the read) and ``fetched_at`` is the read time of the oldest unsettled bar, so the next read
        # after TODAY_TTL_SECONDS re-reads them once (in the same call as its tail: no extra Kite call).
        old_unsettled = None
        if self.settled < self.hi:
            first = max(self.settled + ONE_S, self.lo)
            if first < lo:
                old_unsettled = first                       # unsettled bars before this read's range are kept
            elif hi < self.hi:
                old_unsettled = max(first, hi + ONE_S)      # ... or after it
        new_unsettled = max(settled + ONE_S, lo) if settled < hi else None
        starts = [s for s in (old_unsettled, new_unsettled) if s is not None]
        top = max(hi, self.hi)
        merged_settled = min(starts) - ONE_S if starts else top
        oldest = self.fetched_at if old_unsettled is not None else fetched_at
        return Piece(min(lo, self.lo), top, merged_settled, oldest, [c for _o, c in merged], [o for o, _c in merged])


def last_possible_bar_end(interval: str, quiet: datetime | None) -> datetime | None:
    """T-1716: the end (open + step - 1 s, strictly inside that bar) of the last bar that can exist before the next
    pre-open, given ``quiet`` (the close that began the quiet spell); None when bars can still form."""
    if quiet is None:
        return None
    return last_bar_open(interval, naive_ist(quiet) - ONE_S) + bar_step(interval) - ONE_S


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day)
    return start, start + timedelta(days=1) - ONE_S


def empty_piece(day: date, fetched_at: float) -> Piece:
    """A whole final day Kite answered with nothing (owner 16 Nov 2026): no bar from midnight to midnight, settled."""
    lo, hi = _day_bounds(day)
    return Piece(lo, hi, hi, fetched_at, [], [])


# Second review C: the history_asked state of a FIRST empty answer (provisional): asked again after TODAY_TTL_SECONDS.
EMPTY_ONCE = "KITE_EMPTY_ONCE"


def provisional_empty_piece(day: date, fetched_at: float) -> Piece:
    """A day Kite answered with nothing ONCE: served as empty for TODAY_TTL_SECONDS (nothing settled), then asked again."""
    lo, hi = _day_bounds(day)
    return Piece(lo, hi, lo - ONE_S, fetched_at, [], [])


def whole_days(interval: str, span: tuple[datetime, datetime]) -> list[date]:
    """The days whose every possible bar lies inside ``span`` (an empty answer for ``span`` says those days have none):
    a day candle opens at midnight; an intraday session day from its grid open to the end of its last bar (the session
    owner's close, shared.session.quiet_since); a day that is no session from midnight to midnight."""
    out, d = [], span[0].date()
    while d <= span[1].date():
        lo_d, hi_d = _day_bounds(d)
        if interval == "day":
            whole = span[0] <= lo_d <= span[1]
        elif not shared.session.may_be_session(d):
            whole = span[0] <= lo_d and span[1] >= hi_d
        else:
            close = shared.session.quiet_since(datetime.combine(d, datetime.max.time(), IST))
            opened = datetime.combine(d, shared.session.grid_open(d))
            whole = (close is not None and close.date() == d and span[0] <= opened
                     and span[1] >= last_possible_bar_end(interval, close))
        if whole:
            out.append(d)
        d += timedelta(days=1)
    return out


def read_day_pieces(db: Path, day: date, interval: str) -> list[tuple[str, int, Piece]]:
    """(token, oi flag, Piece) of every held ``interval`` piece of ``day`` in a ``history_days.sqlite3`` file, opened
    READ-ONLY (``mode=ro``): the after-close reports (settle_reconcile, backtest.tools.option_bar_shadow) read
    market-data's store this way and never write it, never ask Kite."""
    import sqlite3
    conn = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True, timeout=30)
    try:
        rows = conn.execute("SELECT token, oi, lo, hi, settled, fetched_at, candles FROM history_days WHERE interval = ? "
                            "AND day = ?", (interval, day.isoformat())).fetchall()
    finally:
        conn.close()
    return [(str(token), int(oi), Piece(datetime.fromisoformat(lo), datetime.fromisoformat(hi),
                                        datetime.fromisoformat(settled), float(fetched_at),
                                        json.loads(zlib.decompress(blob))))
            for token, oi, lo, hi, settled, fetched_at, blob in rows]


# T-3019 (live 5 Nov: market-data reads p95 1.2 s, historical the busiest route): every read and write of the store ran
# on ONE worker thread and a read that fetched from Kite waited there for its own save; a disk load also wrote
# (``used_at``), so loads queued behind every pending save and took SQLite's write lock (after a restart or during the
# after-close batch: dozens of saves ahead of each load). Now writes (save, used_at, drop) stay on one writer thread
# per database file, in order, and are not awaited by the read that caused them (its pieces are in memory already);
# loads are pure SELECTs on a reader thread of their own (WAL: a reader never waits for the writer). A load waits only
# for the writes already submitted for its own (token, interval, oi), so it always reads the newest held bars.
_WRITERS: dict[str, ThreadPoolExecutor] = {}
_PENDING: dict[tuple[str, tuple], set[Future]] = {}
_REGISTRY = threading.Lock()


def _writer(path: Path) -> ThreadPoolExecutor:
    """The one writer thread of ``path``, shared by every store on the file (writes stay in submission order)."""
    key = os.path.abspath(path)
    with _REGISTRY:
        pool = _WRITERS.get(key)
        if pool is None:
            pool = _WRITERS[key] = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history-days-write")
        return pool


_PIECE = "token = ? AND interval = ? AND oi = ? AND day = ?"   # the WHERE of one piece (history_days, history_days_batch)


class DiskStore:
    """Held pieces in SQLite (shared pool: WAL, synchronous=NORMAL, busy_timeout). One writer thread per file does every
    write, in order; loads run on a reader thread (T-3019) and never queue behind the writes of other instruments."""

    SCHEMA = """CREATE TABLE IF NOT EXISTS history_days (
        token TEXT NOT NULL, interval TEXT NOT NULL, oi INTEGER NOT NULL, day TEXT NOT NULL,
        lo TEXT NOT NULL, hi TEXT NOT NULL, settled TEXT NOT NULL, fetched_at REAL NOT NULL,
        candles BLOB NOT NULL, rows INTEGER NOT NULL, bytes INTEGER NOT NULL, used_at REAL NOT NULL,
        PRIMARY KEY (token, interval, oi, day)) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS history_days_used ON history_days (used_at);
        CREATE TABLE IF NOT EXISTS history_asked (
        token TEXT NOT NULL, interval TEXT NOT NULL, oi INTEGER NOT NULL, day TEXT NOT NULL,
        state TEXT NOT NULL, asked_at TEXT NOT NULL,
        PRIMARY KEY (token, interval, oi, day)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS history_days_batch (
        token TEXT NOT NULL, interval TEXT NOT NULL, oi INTEGER NOT NULL, day TEXT NOT NULL,
        PRIMARY KEY (token, interval, oi, day)) WITHOUT ROWID;"""
    # T-3781 review S1: the batch budget's flag lives in its own table (a row = a piece stored for batch callers only),
    # so ``history_days`` keeps its shape: the image before it (positional 12-value insert) still writes after a
    # rollback. That image never touches this table; rows whose piece is gone are cleared on the next start (_ready).
    BATCH_JOIN = "history_days_batch b JOIN history_days d USING (token, interval, oi, day)"

    def __init__(self, path: Path, max_bytes: int, clock=time.time):
        self.path, self.max_bytes, self.clock = Path(path), max_bytes, clock
        self.pool = _writer(self.path)
        self.reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history-days-read")
        self.bytes: int | None = None
        self._batch_settled = False     # T-4199: the batch flags' clean-up and byte total queued (``_prepare_reads``)
        self.batch_bytes = 0            # bytes of pieces stored for batch callers only (BATCH_DISK_SHARE)
        self.batch_max = int(max_bytes * BATCH_DISK_SHARE)
        # Review 17 Nov (finding 6): rows of ``history_asked`` (one per token, interval, oi and day Kite answered with
        # nothing after it settled, tokens never seen with bars only; ~80 bytes each, never trimmed: a few MB a year at
        # the measured band volume). Shown on /health (historical_cache.disk.asked_rows); reset: history_gaps module text.
        self.asked_rows = 0
        self.evicted = 0
        self.write_errors = 0           # T-3019: writes no read awaits are counted here (/health disk_errors)
        self.auto_vacuum: int | None = None   # T-3962: the file's PRAGMA auto_vacuum once opened (2 = INCREMENTAL)
        self.vacuum: dict = {"state": "not needed"}   # T-3962: the one-time conversion's outcome (/health)
        self.vacuum_returned_pages = 0  # T-3962: free pages handed back after evictions, since start
        self._shrunk = 0                # T-3962: free pages to give back once the write just made has committed

    def _connect(self):
        from shared.observability.sqlite_pool import pooled_connection
        return pooled_connection(self.path, busy_ms=30000)

    def _ready(self, conn, batch: bool = True) -> None:
        """The file's schema and totals, once per store. ``batch=False`` (the read path's ``_prepare_reads``) leaves out
        the two scans that need the batch flags' pieces (orphan clean-up, batch byte total): ``_settle_batch`` does them
        on the writer thread after the first read has been answered (T-4199)."""
        if self.bytes is None:
            if conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0:
                # T-3962: only a file with no table takes it, and the WAL header the pool wrote already needs the
                # (instant, empty-file) VACUUM to apply it
                conn.commit()
                conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
                conn.execute("VACUUM")
            conn.executescript(self.SCHEMA)
            self.auto_vacuum = int(conn.execute("PRAGMA auto_vacuum").fetchone()[0])
            if batch:
                self._clear_orphan_flags(conn)
                self.batch_bytes = self._batch_total(conn)
            self.bytes = int(conn.execute("SELECT COALESCE(SUM(bytes), 0) FROM history_days").fetchone()[0])
            self.asked_rows = int(conn.execute("SELECT COUNT(*) FROM history_asked").fetchone()[0])

    @staticmethod
    def _clear_orphan_flags(conn) -> None:
        # flags of pieces deleted meanwhile (by an older image after a rollback) are cleared
        conn.execute("DELETE FROM history_days_batch WHERE NOT EXISTS (SELECT 1 FROM history_days d WHERE "
                     "d.token = history_days_batch.token AND d.interval = history_days_batch.interval AND "
                     "d.oi = history_days_batch.oi AND d.day = history_days_batch.day)")

    def _batch_total(self, conn) -> int:
        return int(conn.execute(f"SELECT COALESCE(SUM(d.bytes), 0) FROM {self.BATCH_JOIN}").fetchone()[0])

    async def run(self, fn, *args):
        """``fn`` on the writer thread, awaited (holds_token, drop_token: after every write submitted before them)."""
        return await asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    def _prepare(self) -> None:
        with self._connect() as conn:
            self._ready(conn)

    def _prepare_reads(self) -> None:
        """T-4199 (live 19 Nov 22:14-22:32, every market-data restart: ``_prepare`` held the writer thread 6-15 s and the
        first reads of the day waited for it; reproduced on a copy of the 435 MB file with a cold page cache: 8.0 s, of
        which 9.8 s of the join of the 2,676 batch flags with their pieces' ``bytes``, a column that sits behind the
        candles blob, so each lookup walks its overflow pages): the first load only needs the file ready and its total
        bytes (~1.2 s cold). The batch flags' clean-up and byte total run next on the same writer thread
        (``_settle_batch``), after the writes already queued, and no read waits for them."""
        with self._connect() as conn:
            self._ready(conn, batch=False)
        if not self._batch_settled:
            self._batch_settled = True
            self.pool.submit(self._counted, self._settle_batch)

    def _settle_batch(self) -> None:
        """The orphan batch flags cleared and the batch byte total read from the file, on the writer thread (so no other
        write runs between the read and the assignment: every write queued before it has committed and every later one
        adds its own change to this exact total)."""
        with self._connect() as conn:
            self._clear_orphan_flags(conn)
            self.batch_bytes = self._batch_total(conn)

    def _pending_key(self, base: tuple) -> tuple[str, tuple]:
        return os.path.abspath(self.path), tuple(base)

    def save_later(self, base: tuple, pieces: dict[date, Piece], batch: bool = False) -> Future:
        """``save`` submitted to the writer thread; returns at once (T-3019: the read that fetched the pieces holds them
        in memory already). A load of the same (token, interval, oi) waits for it; a failure counts in write_errors."""
        key = self._pending_key(base)
        future = self.pool.submit(self._counted, self.save, base, pieces, batch)
        with _REGISTRY:
            _PENDING.setdefault(key, set()).add(future)

        def _done(f, key=key):
            with _REGISTRY:
                rows = _PENDING.get(key)
                if rows is not None:
                    rows.discard(f)
                    if not rows:
                        _PENDING.pop(key, None)
        future.add_done_callback(_done)
        return future

    def _counted(self, fn, *args) -> None:
        """A write on the writer thread that no read awaits: a failure is counted (disk_errors), the memory copy stays."""
        try:
            fn(*args)
        except Exception:               # noqa: BLE001 - counted on /health (historical_cache.disk_errors), never lost
            self.write_errors += 1

    async def load_async(self, base: tuple, first: date, last: date) -> dict[date, Piece]:
        """``load`` on the reader thread (T-3019), after the writes already submitted for ``base``; the use is recorded
        by the reader's batched touches (``HistoryDays``, ``touch_keys`` on the writer thread), never inside the load."""
        if self.bytes is None:
            await self.run(self._prepare_reads)
        with _REGISTRY:
            pending = list(_PENDING.get(self._pending_key(base), ()))
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.reader, self._load_after, pending, base, first, last)

    def _load_after(self, pending: list[Future], base: tuple, first: date, last: date) -> dict[date, Piece]:
        if pending:
            futures_wait(pending)       # only this instrument's own submitted writes: the newest held bars are read
        return self.load(base, first, last)

    def touch_keys(self, keys: dict[tuple, bool]) -> None:
        """The pieces ``keys`` ((token, interval, oi, day) -> read by a caller outside BATCH_CALLERS) were used now: the
        least-recently-used order of _trim. A piece read by such a caller leaves the batch budget (the main set holds
        it from now on). One write for the whole batch (owner 16 Nov 2026: no write per read)."""
        if not keys:
            return
        now = self.clock()
        rows = [(now, k[0], k[1], k[2], k[3].isoformat()) for k in keys]
        promote = [(k[0], k[1], k[2], k[3].isoformat()) for k, interactive in keys.items() if interactive]
        with self._connect() as conn:
            self._ready(conn)
            conn.executemany("UPDATE history_days SET used_at = ? WHERE token = ? AND interval = ? AND oi = ? AND "
                             "day = ?", rows)
            for key in promote:
                hit = conn.execute(f"SELECT d.bytes FROM {self.BATCH_JOIN} WHERE b.token = ? AND b.interval = ? AND "
                                   "b.oi = ? AND b.day = ?", key).fetchone()
                if hit is not None:
                    conn.execute("DELETE FROM history_days_batch WHERE %s" % _PIECE, key)
                    self.batch_bytes -= int(hit[0])

    def load(self, base: tuple, first: date, last: date) -> dict[date, Piece]:
        """The held pieces of ``base`` in [first, last]; a pure read (T-3019: ``touch`` records the use)."""
        token, interval, oi = base
        with self._connect() as conn:
            if self.bytes is None:      # a direct call on a new file (load_async prepares on the writer first)
                self._ready(conn)
            # T-4303: each read in ONE SQLite step (a row at a time waits for an interpreter turn each beside busy threads);
            # the compressed candles are a BLOB, which JSON cannot carry: they travel as hex text and are decoded here
            rows = packed_rows(conn, "SELECT day, lo, hi, settled, fetched_at, hex(candles) FROM history_days WHERE token = ? "
                               "AND interval = ? AND oi = ? AND day BETWEEN ? AND ?",
                               (token, interval, oi, first.isoformat(), last.isoformat()), 6)
            asked = packed_rows(conn, "SELECT day, state, asked_at FROM history_asked WHERE token = ? AND interval = ? AND "
                                "oi = ? AND day BETWEEN ? AND ?",
                                (token, interval, oi, first.isoformat(), last.isoformat()), 3)
        out = {}
        for day, lo, hi, settled, fetched_at, blob in rows:
            out[date.fromisoformat(day)] = Piece(datetime.fromisoformat(lo), datetime.fromisoformat(hi),
                                                 datetime.fromisoformat(settled), float(fetched_at),
                                                 json.loads(zlib.decompress(bytes.fromhex(blob))))
        for day, state, asked_at in asked:    # owner 16 Nov 2026: a final day Kite had nothing for, never asked again
            d = date.fromisoformat(day)
            if d in out:
                continue
            if history_gaps.settled_empty(interval, d, {"state": state, "asked_at": asked_at}):
                out[d] = empty_piece(d, datetime.fromisoformat(asked_at).timestamp())
            elif state == EMPTY_ONCE:          # second review C: one empty answer so far; the next read asks again
                out[d] = provisional_empty_piece(d, datetime.fromisoformat(asked_at).timestamp())
        return out

    def save_asked(self, base: tuple, records: dict[str, dict]) -> None:
        """The answers of ``base`` (history_gaps.note_answers: ISO day -> state, asked_at) recorded; never trimmed."""
        token, interval, oi = base
        with self._connect() as conn:
            self._ready(conn)
            conn.executemany("INSERT OR REPLACE INTO history_asked VALUES (?, ?, ?, ?, ?, ?)",
                             [(token, interval, oi, day, r["state"], r["asked_at"]) for day, r in records.items()])
            self.asked_rows = int(conn.execute("SELECT COUNT(*) FROM history_asked").fetchone()[0])

    def save(self, base: tuple, pieces: dict[date, Piece], batch: bool = False) -> None:
        """``pieces`` stored. ``batch``: stored for a batch caller (BATCH_CALLERS): a new piece joins the batch budget; a
        piece the main set already holds stays in it (as in memory, ``HistoryDays._put``)."""
        token, interval, oi = base
        now = self.clock()
        with self._connect() as conn:
            self._ready(conn)
            for day, piece in pieces.items():
                blob = zlib.compress(json.dumps(piece.candles, separators=(",", ":")).encode(), 6)
                key = (token, interval, oi, day.isoformat())
                old = conn.execute("SELECT bytes FROM history_days WHERE %s" % _PIECE, key).fetchone()
                was_batch = old is not None and conn.execute(
                    "SELECT 1 FROM history_days_batch WHERE %s" % _PIECE, key).fetchone() is not None
                size = len(blob) + ROW_OVERHEAD_BYTES
                flag = batch and (old is None or was_batch)
                conn.execute("INSERT OR REPLACE INTO history_days (token, interval, oi, day, lo, hi, settled, "
                             "fetched_at, candles, rows, bytes, used_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (*key, piece.lo.isoformat(), piece.hi.isoformat(), piece.settled.isoformat(),
                              piece.fetched_at, blob, len(piece.candles), size, now))
                if flag:
                    conn.execute("INSERT OR IGNORE INTO history_days_batch VALUES (?, ?, ?, ?)", key)
                elif was_batch:
                    conn.execute("DELETE FROM history_days_batch WHERE %s" % _PIECE, key)
                self.bytes += size - (int(old[0]) if old else 0)
                self.batch_bytes += (size if flag else 0) - (int(old[0]) if was_batch else 0)
            self._trim(conn)
        if self._shrunk:
            self._give_back()

    def _give_back(self) -> None:
        """T-3962: ``PRAGMA incremental_vacuum(n)`` after the write committed. It frees ONE page per statement step and
        Python's ``execute`` steps once (measured, SQLite 3.37: 1 page of 1,000), so it runs through ``executescript``,
        which steps to the end; then a checkpoint, because in WAL mode the file only shrinks when the log is copied."""
        pages, self._shrunk = self._shrunk, 0
        with self._connect() as conn:
            conn.commit()
            conn.executescript(f"PRAGMA incremental_vacuum({int(pages)});")
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchall()
        self.vacuum_returned_pages += pages

    def holds_token(self, token: str) -> bool:
        """T-2639: True when any piece of ``token`` with bars is stored."""
        with self._connect() as conn:
            self._ready(conn)
            return conn.execute("SELECT 1 FROM history_days WHERE token = ? AND rows > 0 LIMIT 1",
                                (token,)).fetchone() is not None

    def drop_token(self, token: str) -> int:
        """T-2636: every held piece of ``token`` (all intervals, oi flags, days) deleted; returns the rows deleted."""
        with self._connect() as conn:
            self._ready(conn)
            gone = conn.execute("SELECT COUNT(*), COALESCE(SUM(bytes), 0) FROM history_days WHERE token = ?",
                                (token,)).fetchone()
            gone_batch = int(conn.execute(f"SELECT COALESCE(SUM(d.bytes), 0) FROM {self.BATCH_JOIN} WHERE b.token = ?",
                                          (token,)).fetchone()[0])
            conn.execute("DELETE FROM history_days_batch WHERE token = ?", (token,))
            conn.execute("DELETE FROM history_days WHERE token = ?", (token,))
            conn.execute("DELETE FROM history_asked WHERE token = ?", (token,))
            self.asked_rows = int(conn.execute("SELECT COUNT(*) FROM history_asked").fetchone()[0])
            self.bytes -= int(gone[1])
            self.batch_bytes -= gone_batch
            return int(gone[0])

    def drop_base(self, base: tuple) -> int:
        """T-3781 review S2: every held piece (and answer record) of one (token, interval, oi) deleted; returns the rows."""
        where, args = "token = ? AND interval = ? AND oi = ?", tuple(base)
        with self._connect() as conn:
            self._ready(conn)
            gone = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(bytes), 0) FROM history_days WHERE {where}",
                                args).fetchone()
            gone_batch = int(conn.execute(f"SELECT COALESCE(SUM(d.bytes), 0) FROM {self.BATCH_JOIN} WHERE b.token = ? "
                                          "AND b.interval = ? AND b.oi = ?", args).fetchone()[0])
            for table in ("history_days", "history_days_batch", "history_asked"):
                conn.execute(f"DELETE FROM {table} WHERE {where}", args)
            self.asked_rows = int(conn.execute("SELECT COUNT(*) FROM history_asked").fetchone()[0])
            self.bytes -= int(gone[1])
            self.batch_bytes -= gone_batch
            return int(gone[0])

    def _trim(self, conn) -> None:
        """Batch callers' pieces over their own budget (``batch_max``) out, least recently used first, until under 90 %
        of it; then, while the store is over its bound, least recently used pieces out (batch pieces first) until it is
        under 90 % of it."""
        if self.batch_bytes > self.batch_max:
            self._evict(conn, f"SELECT d.token, d.interval, d.oi, d.day, d.bytes, 1 FROM {self.BATCH_JOIN} ORDER BY "
                              "d.used_at", lambda: self.batch_bytes <= int(self.batch_max * 0.9))
        if self.bytes > self.max_bytes:
            self._evict(conn, "SELECT d.token, d.interval, d.oi, d.day, d.bytes, b.token IS NOT NULL AS batch FROM "
                              "history_days d LEFT JOIN history_days_batch b USING (token, interval, oi, day) ORDER BY "
                              "batch DESC, d.used_at", lambda: self.bytes <= int(self.max_bytes * 0.9))
        self._shrink(conn)

    def _shrink(self, conn) -> None:
        """T-3962: the free pages an eviction left go back to the file system (INCREMENTAL auto_vacuum), at most
        VACUUM_STEP_PAGES a write; a file not yet converted keeps them (upkeep converts it off market)."""
        if self.auto_vacuum != INCREMENTAL_VACUUM:
            return
        free = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
        if free > VACUUM_KEEP_PAGES:
            self._shrunk = min(free - VACUUM_KEEP_PAGES, VACUUM_STEP_PAGES)   # given back after this write commits

    def file_bytes(self) -> int | None:
        """The database file's size on disk (the WAL beside it is not counted)."""
        try:
            return os.stat(self.path).st_size
        except OSError:
            return None

    def convert_to_incremental(self, free_bytes=None) -> dict:
        """T-3962, writer thread, off market only (HistoryDays.upkeep): a file made without auto_vacuum is converted once
        by ``PRAGMA auto_vacuum = INCREMENTAL`` then ``VACUUM`` (https://sqlite.org/lang_vacuum.html: the file is rebuilt
        in a temporary copy, so the disk must hold about twice its size, and in WAL mode the log grows by its size).
        Skipped with its reason, and written on /health, when the disk is short; readers go on (WAL). Never raises."""
        began = time.monotonic()
        try:
            with self._connect() as conn:
                self._ready(conn)
                if self.auto_vacuum == INCREMENTAL_VACUUM:
                    self.vacuum = {"state": "not needed"}
                    return self.vacuum
                before = self.file_bytes() or 0
                free = (free_bytes or (lambda path: shutil.disk_usage(path).free))(self.path.parent)
                if free < VACUUM_DISK_FACTOR * before:
                    self.vacuum = {"state": "skipped", "reason": "the disk has too little free space for the rebuild",
                                   "file_bytes": before, "free_bytes": int(free)}
                    return self.vacuum
                conn.commit()                                   # VACUUM cannot run inside a transaction
                conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
                conn.execute("VACUUM")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()   # the rebuilt file reaches the main file
                self.auto_vacuum = int(conn.execute("PRAGMA auto_vacuum").fetchone()[0])
                self.vacuum = {"state": "done", "seconds": round(time.monotonic() - began, 1), "file_bytes_before": before,
                               "file_bytes_after": self.file_bytes()}
        except Exception as exc:   # noqa: BLE001 - the file stays as it was; /health says why, the next start tries again
            self.vacuum = {"state": "failed", "reason": type(exc).__name__}
        return self.vacuum

    def _evict(self, conn, query: str, done) -> None:
        for key in conn.execute(query).fetchall():
            if done():
                break
            conn.execute("DELETE FROM history_days WHERE %s" % _PIECE, tuple(key[:4]))
            if key[5]:
                conn.execute("DELETE FROM history_days_batch WHERE %s" % _PIECE, tuple(key[:4]))
                self.batch_bytes -= int(key[4])
            self.bytes -= int(key[4])
            self.evicted += 1


class HistoryDays:
    def __init__(self, path: Path | None = None, *, max_disk_bytes: int | None = None,
                 max_memory_candles: int = MAX_MEMORY_CANDLES, max_exact_candles: int = MAX_EXACT_CANDLES,
                 max_batch_candles: int = MAX_BATCH_MEMORY_CANDLES,
                 wall=time.time, now=lambda: datetime.now(IST),
                 quiet=None):
        if max_disk_bytes is None:
            try:
                max_disk_bytes = int(float(os.getenv("INSIGHT_HISTORY_DAYS_MAX_MB", "") or DEFAULT_MAX_DISK_MB) * 1e6)
            except ValueError:
                max_disk_bytes = int(DEFAULT_MAX_DISK_MB * 1e6)
        self.disk = DiskStore(path, max_disk_bytes) if path is not None else None
        self.max_memory_candles, self.max_exact_candles = max_memory_candles, max_exact_candles
        self._wall, self._now = wall, now
        self._quiet = quiet or shared.session.no_bar_since  # now -> the close no bar has opened since, or None (T-3033)
        self._pieces: OrderedDict[tuple, Piece] = OrderedDict()     # (token, interval, oi, day) -> Piece
        self._candles = 0
        self.pressure_candles: int | None = None   # T-4043: the governor's lower cap while memory is short
        self.max_batch_candles = max_batch_candles
        self._batch: OrderedDict[tuple, int] = OrderedDict()        # T-2983: keys held for batch callers -> candles
        self._batch_candles = 0
        self._known: set[tuple] = set()                             # (token, interval, oi) seen with bars
        self._empties: OrderedDict[tuple, None] = OrderedDict()     # keys of empty pieces (MAX_EMPTY_PIECES)
        self._empty_at: dict[tuple, float] = {}                     # held day candle answered empty: when (B)
        self._loaded: set[tuple] = set()                            # (token, interval, oi, day) looked up on disk
        self._touched: dict[tuple, bool] = {}                       # used since the last touch write -> interactive
        self._inflight: dict[tuple, list[tuple[datetime, datetime, asyncio.Future, int]]] = {}   # + lane rank
        self._exact: OrderedDict[tuple, tuple[float | None, list]] = OrderedDict()
        self._exact_candles = 0
        self._batch_exact: OrderedDict[tuple, int] = OrderedDict()  # keys of _exact held for batch callers -> candles
        self._batch_exact_candles = 0
        self._exact_inflight: dict[tuple, tuple[asyncio.Future, int]] = {}         # key -> (task, lane rank)
        self.counters = {"requests": 0, "hits": 0, "misses": 0, "coalesced": 0, "upstream_calls": 0, "partial": 0,
                         "upstream_errors": 0, "day_piece_hits": 0, "day_pieces_fetched": 0, "stored": 0,
                         "empty_not_stored": 0, "empty_recorded": 0, "empty_once": 0, "exact_window": 0, "exact_hits": 0, "disk_loads": 0,
                         "disk_errors": 0, "memory_evicted": 0, "exact_evicted": 0, "rechecks": 0, "readjusted": 0,
                         "close_rereads": 0, "closes_corrected": 0,
                         "readjust_unverified": 0, "batch_evicted": 0, "closed_hits": 0, "forming_bar_not_stored": 0,
                         "stream_tails": 0}     # T-2273: misses answered by the collector's stream, no Kite call
        self.session_grid: dict[tuple, dict] = {}                   # T-3149: (day, interval) -> session_grid_check
        self._rechecked: dict[tuple, date] = {}                     # (token, interval, oi) -> session re-read (T-2636)
        self._close_reread: dict[tuple, date] = {}                  # (token, interval, oi) -> session close read (T-3186)
        self.by_caller: dict[str, dict[str, int]] = {}
        self._evict_logged: dict[str, date] = {}                    # T-4076: cache -> IST day its eviction was logged

    def memory_entries(self) -> dict[str, int]:
        """T-4076: what this cache holds now, in the units of its caps (memory_budget)."""
        return {"history_candles": self._candles, "history_exact_candles": self._exact_candles,
                "history_empty_pieces": len(self._empties), "history_loaded_keys": len(self._loaded)}

    def _evicted(self, cache: str, message: str, *args) -> None:
        from market_data.memory_budget import note_eviction
        note_eviction(self._evict_logged, cache, self._now().date(), message, *args)

    @staticmethod
    def _mark_session(marks: dict, base: tuple, session: date) -> None:
        """T-4076: ``marks`` (base -> the session it was read in) keeps the current session's marks only. A mark is
        compared with the CURRENT session (recheck / reread_close), so an earlier session's mark is never used again;
        before, one stayed for every (token, interval, oi) ever re-read, for the life of the process."""
        if marks and next(iter(marks.values())) != session:
            stale = [k for k, held in marks.items() if held != session]
            for k in stale:
                del marks[k]
        marks[base] = session

    # -- counters ---------------------------------------------------------------------------------------------------
    def _count(self, caller: str, name: str, n: int = 1) -> None:
        self.counters[name] += n
        if name not in CALLER_COUNTS:
            return
        if caller not in self.by_caller and len(self.by_caller) >= MAX_CALLERS:
            caller = "other"
        row = self.by_caller.setdefault(caller, dict.fromkeys(CALLER_COUNTS, 0))
        row[name] += n

    def stats(self) -> dict:
        disk = self.disk
        counters = dict(self.counters)
        if disk is not None:
            counters["disk_errors"] += disk.write_errors
        return {**counters, "entries": len(self._pieces), "candles": self._candles,
                "batch_entries": len(self._batch), "batch_candles": self._batch_candles,
                "exact_entries": len(self._exact), "exact_candles": self._exact_candles,
                "batch_exact_entries": len(self._batch_exact), "batch_exact_candles": self._batch_exact_candles,
                "session_grid": list(self.session_grid.values()),
                "disk": None if disk is None else {"path": disk.path.name, "bytes": disk.bytes,
                                                   "max_bytes": disk.max_bytes, "evicted": disk.evicted,
                                                   "batch_bytes": disk.batch_bytes, "batch_max_bytes": disk.batch_max,
                                                   "asked_rows": disk.asked_rows,
                                                   "file_bytes": disk.file_bytes(),   # T-3962: the file, not the payload
                                                   "auto_vacuum": disk.auto_vacuum, "vacuum": dict(disk.vacuum),
                                                   "vacuum_returned_pages": disk.vacuum_returned_pages},
                "by_caller": {name: dict(row) for name, row in sorted(self.by_caller.items())},
                "limits": {"max_memory_candles": self.max_memory_candles, "max_exact_candles": self.max_exact_candles,
                           "max_batch_candles": self.max_batch_candles, "today_ttl_seconds": TODAY_TTL_SECONDS,
                           "complete_grace_seconds": HISTORY_COMPLETE_GRACE_SECONDS,
                           "keyed_by": "token, interval, oi, day"}}

    async def upkeep(self) -> None:
        """T-3962: off market only (no bar has opened since a close: shared.session), a disk file made before
        auto_vacuum was set is converted once, on its writer thread. Called every minute by the service's upkeep loop;
        a no-op in session, once converted, and after one try per process (a skipped or failed try is on /health)."""
        disk = self.disk
        if disk is None or disk.auto_vacuum == INCREMENTAL_VACUUM or disk.vacuum.get("state") in ("done", "skipped", "failed"):
            return
        if self._quiet(self._now()) is None:
            return
        await disk.run(disk.convert_to_incremental)

    def _candle_cap(self) -> int:
        """The candles the main pool may hold now: its bound, or the lower cap the memory governor set under pressure."""
        return self.max_memory_candles if self.pressure_candles is None else min(self.max_memory_candles, self.pressure_candles)

    def relax(self) -> None:
        """The memory pressure is over: the main pool may hold its bound again."""
        self.pressure_candles = None

    def shed(self, keep: float) -> int:
        """T-4043: the memory governor's relief (market_data.memory_budget.govern), on the event loop: what is held now
        is cut to ``keep`` (0-1) of itself, least recently used first (bars, exact windows, empty days, the 'looked up
        on disk' keys). Every piece is still on disk (or one Kite read away): no answer changes. Returns the candles
        released."""
        before = self._candles + self._exact_candles
        target = int(self._candles * keep)
        self.pressure_candles = max(1, target)       # and no more than this until relax(): a reader would refill it
        while self._candles > target and len(self._pieces) > 1:
            gone_key, gone = self._pieces.popitem(last=False)
            self._candles -= len(gone.candles)
            self._empties.pop(gone_key, None)
            self._unbatch(gone_key)
            self._loaded.discard(gone_key)
            self.counters["memory_evicted"] += 1
        target = int(len(self._empties) * keep)
        while len(self._empties) > target:
            gone_key = next(iter(self._empties))
            self._empties.pop(gone_key)
            self._pieces.pop(gone_key, None)
            self._unbatch(gone_key)
            self._loaded.discard(gone_key)
            self.counters["memory_evicted"] += 1
        target = int(self._exact_candles * keep)
        while self._exact and self._exact_candles > target:
            self._exact_drop(next(iter(self._exact)))
            self.counters["exact_evicted"] += 1
        self._loaded.clear()
        return before - (self._candles + self._exact_candles)

    # -- memory -----------------------------------------------------------------------------------------------------
    def _unbatch(self, key: tuple) -> None:
        n = self._batch.pop(key, None)
        if n is not None:
            self._batch_candles -= n

    def _put(self, key: tuple, piece: Piece, batch: bool = False) -> None:
        """Hold ``piece`` in memory. ``batch`` (T-2983): put for a batch caller; a piece already in the main pool stays
        there, a new one joins the batch pool (bounded by ``max_batch_candles``, least recently used first)."""
        old = self._pieces.pop(key, None)
        if old is not None:
            self._candles -= len(old.candles)
        self._empties.pop(key, None)
        if not piece.candles:
            self._empties[key] = None
        in_batch = key in self._batch
        self._unbatch(key)
        self._pieces[key] = piece
        self._candles += len(piece.candles)
        if piece.candles:
            self._known.add(key[:3])
        if batch and (old is None or in_batch):
            self._batch[key] = len(piece.candles)
            self._batch_candles += len(piece.candles)
            while self._batch_candles > self.max_batch_candles and self._batch:
                gone_key, n = self._batch.popitem(last=False)
                self._batch_candles -= n
                self._candles -= len(self._pieces.pop(gone_key).candles)
                self._empties.pop(gone_key, None)
                self._loaded.discard(gone_key)      # still on disk: the next read loads it back
                self.counters["batch_evicted"] += 1
        while self._candles > self._candle_cap() and len(self._pieces) > 1:
            gone_key, gone = self._pieces.popitem(last=False)
            self._candles -= len(gone.candles)
            self._empties.pop(gone_key, None)
            self._unbatch(gone_key)
            self._loaded.discard(gone_key)          # still on disk: the next read loads it back
            self.counters["memory_evicted"] += 1
            self._evicted("history_candles", "The history cache reached its memory bound (%d candles): the least "
                          "recently used days leave memory and are read back from disk when asked", self.max_memory_candles)
        while len(self._empties) > MAX_EMPTY_PIECES:
            gone_key = next(iter(self._empties))
            self._empties.pop(gone_key)
            self._pieces.pop(gone_key, None)
            self._unbatch(gone_key)
            self._loaded.discard(gone_key)
            self.counters["memory_evicted"] += 1
            self._evicted("history_empty_pieces", "The history cache holds its most empty days (%d): the oldest "
                          "leave memory and are read back from disk when asked", MAX_EMPTY_PIECES)

    def _touch(self, key: tuple, batch: bool) -> None:
        """Record that the piece ``key`` was read (its disk ``used_at``), written in batches (``_flush_touches``)."""
        if self.disk is None:
            return
        self._touched[key] = self._touched.get(key, False) or not batch
        if len(self._touched) >= TOUCH_BATCH:
            self._flush_touches()

    def _flush_touches(self) -> None:
        """The recorded uses written in one go on the writer thread (in order with the saves: a trim sees them)."""
        if not self._touched or self.disk is None:
            return
        keys, self._touched = self._touched, {}
        try:
            self.disk.pool.submit(self.disk._counted, self.disk.touch_keys, keys)
        except RuntimeError:                        # the writer is shut down (process exit): nothing to keep
            self.counters["disk_errors"] += 1

    async def _ensure_loaded(self, base: tuple, days: list[date], batch: bool = False) -> None:
        wanted = [d for d in days if base + (d,) not in self._pieces and base + (d,) not in self._loaded]
        if not wanted or self.disk is None:
            return
        try:
            found = await self.disk.load_async(base, wanted[0], wanted[-1])
        except Exception:
            self.counters["disk_errors"] += 1
            return
        if len(self._loaded) > MAX_LOADED_KEYS:     # bound the 'already looked up' set; a miss only costs a disk read
            self._loaded.clear()
            self._evicted("history_loaded_keys", "The history cache's list of days looked up on disk reached %d "
                          "keys and was emptied: the next read of a day looks on disk again", MAX_LOADED_KEYS)
        if not batch:                               # T-2983: a batch lookup is not remembered (read once)
            for d in wanted:
                self._loaded.add(base + (d,))
        for d, piece in found.items():
            if base + (d,) not in self._pieces:     # a newer read that landed meanwhile wins
                self._put(base + (d,), piece, batch)
                self.counters["disk_loads"] += 1

    # -- the read ---------------------------------------------------------------------------------------------------
    async def held(self, token, interval: str, start: datetime, end: datetime, oi: bool) -> list:
        """T-1086: the candles of [start, end] this cache already holds (memory or disk), with NO Kite call. When Kite
        refuses the login (live Sat 24 Oct: token expired), the completed sessions held here are still the truth; a day
        not held adds nothing. Day-piece intervals only (the exact-window cache is not consulted)."""
        start, end = naive_ist(start), naive_ist(end)
        if interval not in INTERVALS:
            return []
        base = (str(token).strip(), interval, int(bool(oi)))
        days = [start.date() + timedelta(days=k) for k in range((end.date() - start.date()).days + 1)]
        await self._ensure_loaded(base, days)
        out: list = []
        for d in days:
            piece = self._pieces.get(base + (d,))
            if piece is not None:
                lo_d, hi_d = _day_bounds(d)
                # review 17 Nov (finding 4): a day candle not settled (the evening's provisional, pre-auction close
                # held for the night) is never served here, as before the night hold
                top = min(end, hi_d, piece.settled) if interval == "day" else min(end, hi_d)
                out.extend(piece.between(max(start, lo_d), top))
        return out

    def _outcome(self, caller: str, name: str, record: dict | None) -> None:
        """Count a read's cache outcome (hits / coalesced / misses) and, T-1976, say it in the caller's ``record``."""
        self._count(caller, name)
        if record is not None:
            record["outcome"] = OUTCOME_WORD[name]

    def _closed_hit(self, record: dict) -> None:
        """T-3033: a read cut at the last bar that can exist, answered from what is held: no source could add to it."""
        if record.get("outcome") == "hit":
            record["outcome"] = "hit_closed"
            self.counters["closed_hits"] += 1

    async def get(self, token, interval: str, start: datetime, end: datetime, oi: bool, fetch,
                  caller: str = "unknown", record: dict | None = None, stream=None) -> list:
        """Candles of [start, end] for ``token``; ``fetch(start, end)`` is the ONE upstream Kite call for a range.
        ``record`` (optional) receives ``outcome``: hit, hit_closed (T-3033: cut at the last bar that can exist and
        served from what is held), coalesced, stream or miss (the read's upstream call record, T-1976).
        ``stream(token, interval, start, end, now)`` (T-2273, market_data.stream_tail): asked first for a missing range
        that lies wholly in today, for an interactive caller; its bars (or None: Kite as before) are never stored."""
        start, end = naive_ist(start), naive_ist(end)
        self._count(caller, "requests")
        record = {} if record is None else record
        now = self._now()
        # The same bars either way: no bar opens after the last possible one, so the cut changes no answer. It comes
        # first: the end it leaves lies inside a bar, so a 'to' on a grid bar no longer makes the window an exact one.
        no_bars_after = last_possible_bar_end(interval, self._quiet(now)) if interval in INTERVALS else None
        cut = no_bars_after is not None and end > no_bars_after
        if cut:
            end = no_bars_after
            if start > end:
                self._outcome(caller, "hits", record)
                self._closed_hit(record)
                return []
        if interval not in INTERVALS or not edges_are_clear(interval, start, end):
            candles = await self._exact_get((str(token), interval, start, end, int(oi)), interval, end, fetch, caller,
                                            record)
            if cut:
                self._closed_hit(record)
            return candles
        base = (str(token).strip(), interval, int(bool(oi)))
        days = [start.date() + timedelta(days=k) for k in range((end.date() - start.date()).days + 1)]
        batch = caller in BATCH_CALLERS             # T-2983: held in the small batch pool
        await self._ensure_loaded(base, days, batch)
        wall = self._wall()
        # Live Thu 5 Nov 01:37: Kite answered the 4 Nov day candle read with nothing after midnight; that empty piece was
        # stored as a completed day and served for good, so the last session stayed 3 Nov. An EMPTY day piece of the
        # previous session (shared.session: it traded, so Kite owes a candle) is served only while fresh
        # (TODAY_TTL_SECONDS) and then asked again: at most one Kite call per token per TTL until the candle exists.
        owed = shared.session.previous_session(naive_ist(now).date()) if interval == "day" else None
        held: list = []                                     # per day (opens, candles) held (T-2273: parsed once)
        first_missing: datetime | None = None
        last_missing: datetime | None = None
        hit_days = 0
        for d in days:
            lo_d, hi_d = _day_bounds(d)
            need_lo, need_hi = max(start, lo_d), min(end, hi_d)
            piece = self._pieces.get(base + (d,))
            covered_to = need_lo - ONE_S                    # how far this day is held from need_lo on
            if piece is not None:
                self._pieces.move_to_end(base + (d,))
                self._touch(base + (d,), batch)
                if base + (d,) in self._batch:
                    if batch:
                        self._batch.move_to_end(base + (d,))
                    else:                           # T-2983: read by an interactive caller: the main pool keeps it
                        self._unbatch(base + (d,))
                if piece.lo <= need_lo:
                    reach = piece.reach(wall)
                    if (d == owed and not piece.candles and wall - piece.fetched_at >= TODAY_TTL_SECONDS
                            and not self._settled_empty(base, interval, d, piece)):
                        reach = need_lo - ONE_S             # the owed session's candle: ask Kite again
                    elif reach < need_hi and (self._night_held(interval, d, piece)
                                              or wall - self._empty_at.get(base + (d,), -1e18) < TODAY_TTL_SECONDS):
                        reach = piece.hi                    # second review B: an empty answer re-asked after the TTL
                    covered_to = min(reach, need_hi)
                    if covered_to >= need_lo:
                        held.append(piece.segment(need_lo, covered_to))
            if covered_to >= need_hi:
                hit_days += 1
                continue
            if first_missing is None:
                first_missing = covered_to + ONE_S          # a bar open (or the caller's from / a day start)
            last_missing = need_hi                          # strictly inside a bar, or a day's end
        if first_missing is None:
            self._outcome(caller, "hits", record)
            if cut:
                self._closed_hit(record)
            self._count(caller, "day_piece_hits", hit_days)
            return [c for _opens, candles in held for c in candles]
        # ONE Kite call from the first to the last missing point: held days before and after it are not asked again;
        # a held day between two holes is re-read by the same call rather than costing a second one.
        span = (first_missing, last_missing)
        # T-2273 (live 30 Oct: 1,708 historical reads / 15 min, mostly decisions' minute reads "to now"): two readers of
        # one token a second apart asked for the same bars with a different ``to`` inside the same forming bar, so the
        # second missed the in-flight call by a second and made its own Kite call. An in-flight fetch from at or before
        # this miss that reaches the bar holding its ``to`` already returns every bar this reader selects (Kite answers
        # every bar with open <= to): the reader joins it.
        # T-2273 (live 29 Oct - 12 Nov: this read's p95 0.5-1.4 s, nearly all of it waiting for a Kite slot): what still
        # went to Kite in session was today's tail, never held while forming or settling. The collector's stream holds
        # the same closed minutes; when it proves the missing range, the stored days and the stream answer, no Kite call.
        if stream is not None and not batch and interval != "day" and span[0].date() == naive_ist(now).date():
            streamed = await stream(token, interval, span[0], span[1], now)
            if streamed is not None:
                self._count(caller, "day_piece_hits", hit_days)
                self._count(caller, "stream_tails")
                if record is not None:
                    record["outcome"] = "stream"
                fetched = [(bar_open(c[0]), c) for c in streamed]
                lo, hi = max(span[0], start), min(span[1], end)
                out = [c for opens, candles in held for c in candles[:bisect_left(opens, span[0])]]
                out += [c for o, c in fetched if lo <= o <= hi]
                return out + [c for opens, candles in held for c in candles[bisect_right(opens, span[1]):]]
        reach = last_bar_open(interval, span[1])
        rank = lane_rank(caller)
        joined = next((f for lo, hi, f, lane in self._inflight.get(base, ())
                       if lo <= span[0] and (span[1] <= hi or last_bar_open(interval, hi) == reach) and lane <= rank
                       and not f.done() and f.get_loop() is asyncio.get_running_loop()), None)
        if joined is not None:
            self._outcome(caller, "coalesced", record)
            fetched = await asyncio.shield(joined)
        else:
            self._outcome(caller, "misses", record)
            self._count(caller, "upstream_calls")
            self._count(caller, "day_piece_hits", hit_days)
            if held:                                # part of the window was held: only the missing range is asked
                self._count(caller, "partial")
                record["partial"] = True
            task = asyncio.ensure_future(self._fetch_span(base, interval, span, fetch, batch, caller))
            entry = (span[0], span[1], task, rank)
            self._inflight.setdefault(base, []).append(entry)

            def _done(t, base=base, entry=entry):
                rows = self._inflight.get(base, [])
                if entry in rows:
                    rows.remove(entry)
                if not rows:
                    self._inflight.pop(base, None)
                if not t.cancelled():
                    t.exception()
            task.add_done_callback(_done)
            fetched = await asyncio.shield(task)
        lo, hi = max(span[0], start), min(span[1], end)
        # T-2273: every open was parsed once (held: from its piece; fetched: by the one fetch all its readers share);
        # before, each reader re-parsed every held and fetched bar's timestamp on the event loop (20-day minute
        # window with a one-bar tail miss, 7,410 bars: 13.7 ms of loop time per read, now 0.25 ms; 5 Nov 2026 local)
        out = [c for opens, candles in held for c in candles[:bisect_left(opens, span[0])]]
        out += [c for o, c in fetched if lo <= o <= hi]
        return out + [c for opens, candles in held for c in candles[bisect_right(opens, span[1]):]]

    # -- corporate-action re-adjustment (T-2636) ----------------------------------------------------------------------
    async def recheck(self, token, interval: str, start: datetime, end: datetime, oi: bool, fetch,
                      caller: str = "unknown", record: dict | None = None) -> tuple[list, bool]:
        """(candles, readjusted): [start, end] read FRESH from Kite once per (token, interval, oi) and trading session,
        compared with the completed bars held for it; any held close that moved (shared.contracts.kite_history
        close_moved) means Kite re-adjusted the history (split / bonus / rights / spin-off / extraordinary dividend:
        Zerodha support, retrieved 2026-11-01), so EVERY held piece of the token (all intervals, oi flags, memory and
        disk, exact windows too) is dropped and the next read refetches it adjusted.

        T-2636 (found 1 Nov 2026): the server chart's daily check re-read its overlap through ``get``, which serves held
        completed days (and held exact windows) without asking Kite, so the check compared the cache with itself and a
        re-adjustment was never seen. The session is shared.session.session_of (the session an instant belongs to: a
        weekend, a holiday or a morning before the pre-open belongs to the last session), so a closed day never re-reads
        what was already re-read in that session; an unverified day (None) fails closed to the plain held read, and
        nothing is marked. When Kite applies an adjustment is not documented (UNVERIFIED: Kite Connect historical docs
        and the Zerodha support article say nothing on timing, retrieved 2026-11-01), so one re-read per session
        catches both an ex-date-morning and a weekend adjustment on the next session. The one Kite call goes through
        ``fetch`` (the shared limiter).

        T-2053 (RECURRING, evening scans 5 and 6 Nov: 688 and 183+ whole-series refetches): the ideas scan's day window runs
        09:15 to 15:35, an exact window, so no day piece ever held its days; T-2639 then read "nothing to compare" as a
        re-adjustment on every token, every evening, and dropped all its held bars. So the fresh day bars are now held (the
        next session has something to compare, and a corrected close replaces the held one), and only a bar whose open
        moved with its close counts as re-adjusted (``candle_readjusted``)."""
        start, end = naive_ist(start), naive_ist(end)
        base = (str(token).strip(), interval, int(bool(oi)))
        session = shared.session.session_of(self._now()) if interval in INTERVALS else None
        if session is None or self._rechecked.get(base) == session:
            return await self.get(token, interval, start, end, oi, fetch, caller=caller, record=record), False
        days = [start.date() + timedelta(days=k) for k in range((end.date() - start.date()).days + 1)]
        await self._ensure_loaded(base, days)
        self._count(caller, "requests")
        self._count(caller, "upstream_calls")
        self._count(caller, "rechecks")
        if record is not None:
            record["outcome"] = "miss"
        try:
            fresh = list(await fetch(start, end))
        except BaseException:
            self._count(caller, "upstream_errors")
            raise                                   # nothing marked: the next read re-reads again
        self._mark_session(self._rechecked, base, session)
        held: dict[datetime, list] = {}
        for d in days:
            piece = self._pieces.get(base + (d,))
            if piece is not None:
                for opened, c in zip(piece.opens, piece.candles):
                    if opened <= piece.settled and len(c) > 4:
                        held[opened] = c
        opens = [bar_open(c[0]) for c in fresh]
        compared = [(o, c) for o, c in zip(opens, fresh) if len(c) > 4 and o in held]
        moved = [c for o, c in compared if candle_readjusted(held[o], c)]
        # T-2639: no held completed bar fell in the re-read range, yet the token holds other pieces (older days, other
        # intervals, exact windows): a move cannot be checked, so the re-read is treated as re-adjusted (the body says
        # readjusted) rather than serving held days that may predate an adjustment next to fresh ones. T-3781 review
        # S2: only the re-read (token, interval, oi) is dropped then, never the token's other intervals (the minute
        # archive's first nightly re-read of ~225 names would have dropped their day and 5-minute pieces, re-asked by
        # ideas' 09:15 scan on the alert path, the T-2053 pattern); a batch caller's unverifiable re-read drops nothing
        # (its fresh answer is stored below and its tool compares it with its own files). A MOVED close still drops
        # the whole token: every interval of it is re-adjusted.
        batch = caller in BATCH_CALLERS
        unverified = not compared and not batch and await self._holds_token(base[0])
        if moved:
            self.counters["readjusted"] += 1
            await self.drop_token(base[0])
        elif unverified:
            self.counters["readjust_unverified"] += 1
            await self.drop_base(base)
        if interval == "day" and opens:   # whole days only, from the first bar Kite gave to the last: no empty day invented
            await self._store(base, interval, (_day_bounds(min(opens).date())[0], _day_bounds(max(opens).date())[1]),
                              list(zip(opens, fresh)), batch, caller)
        elif interval != "day" and edges_are_clear(interval, start, end):
            # Owner 16 Nov 2026 (T-3781): the batch tools re-read their overlap through this read once per session (the
            # minute archive, the replay universe, the backtest night fetch: the same tokens and intervals); the fresh
            # intraday bars were never held, so each later reader of the same days asked Kite again. A window whose
            # edges are clear is stored like any read (completed bars only, never a forming one: _store), so the next
            # reader of those days is served from them.
            await self._store(base, interval, (start, end), list(zip(opens, fresh)), batch, caller)
        return [c for o, c in zip(opens, fresh) if start <= o <= end], bool(moved or unverified)

    async def reread_close(self, token, interval: str, start: datetime, end: datetime, oi: bool, fetch,
                           caller: str = "unknown", record: dict | None = None) -> tuple[list, bool]:
        """(candles, readjusted): T-3186, the settled read of the newest day candles. ``recheck`` allows one read per
        session and that read is the same evening's, before Kite's correction (6 Nov 2026: 193 of 223 names); plain reads
        then serve the held candle for good. So once per (token, interval, oi) inside ``day_close_reread_due`` the range is
        read fresh and the held days (and this token's exact day windows) take Kite's values. A corrected close keeps every
        held bar (T-2053: nothing is dropped, not even when no held bar could be compared); only a bar whose open moved with
        its close is a re-adjustment (``candle_readjusted``). Outside that spell, or a second time, it is the plain read."""
        start, end = naive_ist(start), naive_ist(end)
        base = (str(token).strip(), interval, int(bool(oi)))
        session = shared.session.day_close_reread_due(self._now()) if interval == "day" else None
        if session is None or self._close_reread.get(base) == session:
            return await self.get(token, interval, start, end, oi, fetch, caller=caller, record=record), False
        days = [start.date() + timedelta(days=k) for k in range((end.date() - start.date()).days + 1)]
        await self._ensure_loaded(base, days)
        self._count(caller, "requests")
        self._count(caller, "upstream_calls")
        self._count(caller, "close_rereads")
        if record is not None:
            record["outcome"] = "miss"
        try:
            fresh = list(await fetch(start, end))
        except BaseException:
            self._count(caller, "upstream_errors")
            raise                                   # nothing marked: the next read tries again
        self._mark_session(self._close_reread, base, session)
        held: dict[datetime, list] = {}
        for d in days:
            piece = self._pieces.get(base + (d,))
            if piece is not None:
                held.update({o: c for o, c in zip(piece.opens, piece.candles) if len(c) > 4})
        opens = [bar_open(c[0]) for c in fresh]
        compared = [(held[o], c) for o, c in zip(opens, fresh) if len(c) > 4 and o in held]
        readjusted = any(candle_readjusted(old, new) for old, new in compared)
        if readjusted:
            self.counters["readjusted"] += 1
            await self.drop_token(base[0])
        else:
            self.counters["closes_corrected"] += sum(1 for old, new in compared if old[4] != new[4])
            for key in [k for k in self._exact if k[0] == base[0] and k[1] == interval]:
                self._exact_drop(key)
        if opens:   # whole days only, from the first bar Kite gave to the last: no empty day invented
            await self._store(base, interval, (_day_bounds(min(opens).date())[0], _day_bounds(max(opens).date())[1]),
                              list(zip(opens, fresh)), caller in BATCH_CALLERS, caller)
        return [c for o, c in zip(opens, fresh) if start <= o <= end], readjusted

    async def _holds_token(self, token: str) -> bool:
        """T-2639: any held piece with bars, or exact window, of ``token`` in memory or on disk."""
        if any(k[0] == token and p.candles for k, p in self._pieces.items()) or any(k[0] == token for k in self._exact):
            return True
        if self.disk is None:
            return False
        try:
            return await self.disk.run(self.disk.holds_token, token)
        except Exception:
            self.counters["disk_errors"] += 1
            return True                             # cannot tell: fail closed (refetch)

    async def drop_token(self, token: str) -> None:
        """Every held piece and exact window of ``token`` out of memory and disk (a re-adjusted history, T-2636)."""
        for key in [k for k in self._pieces if k[0] == token]:
            self._candles -= len(self._pieces.pop(key).candles)
            self._empties.pop(key, None)
            self._unbatch(key)
        self._loaded = {k for k in self._loaded if k[0] != token}
        self._known = {k for k in self._known if k[0] != token}
        self._empty_at = {k: v for k, v in self._empty_at.items() if k[0] != token}
        for key in [k for k in self._exact if k[0] == token]:
            self._exact_drop(key)
        if self.disk is not None:
            try:
                await self.disk.run(self.disk.drop_token, token)
            except Exception:
                self.counters["disk_errors"] += 1

    async def drop_base(self, base: tuple) -> None:
        """Every held piece and exact window of one (token, interval, oi) out of memory and disk (T-3781 review S2: an
        unverifiable re-read drops what it re-read, never the token's other intervals)."""
        token, interval, oi = base
        for key in [k for k in self._pieces if k[:3] == base]:
            self._candles -= len(self._pieces.pop(key).candles)
            self._empties.pop(key, None)
            self._unbatch(key)
        self._loaded = {k for k in self._loaded if k[:3] != base}
        self._known.discard(base)
        self._empty_at = {k: v for k, v in self._empty_at.items() if k[:3] != base}
        for key in [k for k in self._exact if k[0] == token and k[1] == interval and k[4] == oi]:
            self._exact_drop(key)
        if self.disk is not None:
            try:
                await self.disk.run(self.disk.drop_base, base)
            except Exception:
                self.counters["disk_errors"] += 1

    async def _fetch_span(self, base: tuple, interval: str, span: tuple[datetime, datetime], fetch,
                          batch: bool = False, caller: str = "unknown") -> list:
        """The ONE Kite call for ``span``, stored; returns its bars as (open, candle) pairs (parsed once here)."""
        try:
            candles = list(await fetch(span[0], span[1]))
        except BaseException:
            self._count(caller, "upstream_errors")
            raise                                   # never stored: the next read asks Kite again
        pairs = [(bar_open(c[0]), c) for c in candles]
        await self._store(base, interval, span, pairs, batch, caller)
        return pairs

    def _note_session_grid(self, interval: str, pairs: list) -> None:
        """T-3149: which grid Kite's bars of a special session sit on, on /health (historical_cache.session_grid) and in
        one log line per change, so the Sunday 15-minute check reads a verdict, not candle times."""
        note = session_grid_check(interval, [o for o, _ in pairs])
        if note is None:
            return
        key = (note["day"], interval)
        before = self.session_grid.get(key)
        self.session_grid[key] = note
        if before is None or before["verdict"] != note["verdict"]:
            _log.warning("session_grid day=%s interval=%s session_open=%s first_bar=%s verdict=%s", note["day"], interval,
                         note["session_open"], note["first_bar"], note["verdict"])

    async def _store(self, base: tuple, interval: str, span: tuple[datetime, datetime], pairs: list,
                     batch: bool = False, caller: str = "unknown") -> None:
        if not pairs and base not in self._known:
            self._note_empty(base, interval, span, batch, caller)
            return
        now, wall = naive_ist(self._now()), self._wall()
        complete = complete_through(interval, now, HISTORY_COMPLETE_GRACE_SECONDS)
        settled = complete_through(interval, now, TODAY_TTL_SECONDS)
        quiet_day = self._quiet_day_candle(interval)
        if quiet_day is not None:                   # the quiet session's day candle: held for the night (_night_held)
            complete = max(complete, _day_bounds(quiet_day)[1])
        # The caller's 'to' is strictly inside a bar (edges_are_clear), so the bars it selected run to that bar's end.
        top = min(last_bar_open(interval, span[1]) + bar_step(interval) - ONE_S, complete)
        self._note_session_grid(interval, pairs)
        # T-3149 (audit F5): on the session's grid a bar opening by ``top`` has ended by ``complete``. A bar Kite sends off
        # that grid (a special session anchored elsewhere) may still be forming: stored, it would be served as final for
        # good. Nothing is stored while one is, so the reader gets what Kite sends on every read until it has ended.
        if interval != "day" and any(span[0] <= o <= top and o + bar_step(interval) - ONE_S > complete for o, _ in pairs):
            self.counters["forming_bar_not_stored"] += 1
            return
        by_day: dict[date, list] = {}
        for opened, c in pairs:
            if span[0] <= opened <= top:
                by_day.setdefault(opened.date(), []).append((opened, c))
        changed: dict[date, Piece] = {}
        d = span[0].date()
        while span[0] <= top and d <= top.date():
            lo_d, hi_d = _day_bounds(d)
            lo, hi = max(span[0], lo_d), min(top, hi_d)
            opened = shared.session.grid_open(d)
            if interval != "day" and lo <= lo_d.replace(hour=opened.hour, minute=opened.minute):
                lo = lo_d                           # no bar opens before the 09:15 grid: the piece holds the day's start
            if lo <= hi:
                key = base + (d,)
                piece_settled = min(hi, settled)
                old = self._pieces.get(key)
                rows = sorted(by_day.get(d, []), key=lambda p: p[0])
                if interval == "day" and not rows and old is not None and old.candles:
                    # Review 17 Nov (finding 1): Kite answering a traded day's candle with nothing is a transient (5 Nov
                    # 01:37); it never replaces the held candle, and the day stays unsettled: the held candle is served
                    # for TODAY_TTL_SECONDS, then asked again (second review B: the 300 s rule, not every read)
                    self._empty_at[key] = wall
                    self.counters["empty_not_stored"] += 1
                    d += timedelta(days=1)
                    continue
                self._empty_at.pop(key, None)
                piece = (old.merge(lo, hi, piece_settled, wall, rows) if old is not None
                         else Piece(lo, hi, piece_settled, wall, [c for _o, c in rows], [o for o, _c in rows]))
                self._put(key, piece, batch)
                changed[d] = piece
                self.counters["day_pieces_fetched"] += 1
            d += timedelta(days=1)
        self.counters["stored"] += len(changed)
        if changed and self.disk is not None:
            self._flush_touches()                       # the uses so far, before a save that may trim
            try:
                self.disk.save_later(base, changed, batch)   # T-3019: not awaited; the pieces are in memory already
            except RuntimeError:                        # the writer is shut down (process exit): memory only
                self.counters["disk_errors"] += 1

    def _settled_empty(self, base: tuple, interval: str, day: date, piece: Piece) -> bool:
        """An empty piece that is a FINAL answer (history_gaps.settled_empty): only for a token never seen with bars
        (an instrument that did not trade), asked after the day settled. A token known to have bars owes its candle:
        an empty answer for it is a Kite transient (5 Nov 01:37) and is asked again every TODAY_TTL_SECONDS."""
        if base in self._known or piece.settled < piece.hi:      # known to trade, or only one empty answer so far
            return False
        asked = datetime.fromtimestamp(piece.fetched_at, IST).isoformat()
        return history_gaps.settled_empty(interval, day, {"state": history_gaps.KITE_EMPTY, "asked_at": asked})

    def _quiet_day_candle(self, interval: str) -> date | None:
        """The session whose day candle stopped moving and is still provisional now (shared.session.settled_since with
        day bars: after the CM post-close + settle; day_close_provisional: until the next morning), else None."""
        if interval != "day":
            return None
        now = self._now()
        final = shared.session.settled_since(now, day_bars=True)
        if final is None or not shared.session.day_close_provisional(final.date(), now):
            return None
        return final.date()

    def _night_held(self, interval: str, day: date, piece: Piece) -> bool:
        """Owner 16 Nov 2026 (audit 17 Nov: ideas, the backtest and the replay-lab tools each read the newest day
        candle of the same ~750 names every evening, each a Kite call): the quiet session's day candle read after it
        stopped moving is served to every reader until midnight, then a read after midnight until the next morning,
        when it is no longer provisional (shared.session.day_close_settled_at) and the first read takes Kite's final
        candle once (then it is final). T-3186: measured final at 08:03, still the pre-auction close at 16:28. The held
        candle is provisional: ``held`` (the no-Kite fallback) never returns it."""
        if not piece.candles or self._quiet_day_candle(interval) != day:
            return False
        now = self._now()
        final = shared.session.bars_final_at(now, day_bars=True)
        if final is None:
            return False
        # Review 17 Nov (finding 4): the hold ends at midnight; the first read after it asks Kite once more (a correction
        # made in the evening is seen by the night jobs) and that read is held until the morning.
        midnight = datetime.combine(day + timedelta(days=1), datetime.min.time(), IST)
        since = midnight if naive_ist(now) >= naive_ist(midnight) else final
        return piece.fetched_at >= since.timestamp()

    def _note_empty(self, base: tuple, interval: str, span: tuple[datetime, datetime], batch: bool,
                    caller: str = "unknown") -> None:
        """Owner 16 Nov 2026 (audit 17 Nov: 56 % of the near-ATM band reads were empty answers asked again on every
        run): an empty answer for a token not seen with bars is recorded for the whole days it covered that are FINAL
        and settled (history_gaps.settled_empty: asked from the next morning on). Second review C: "not seen with bars"
        is only this process's memory (``_known`` is empty after every restart), so ONE empty answer is a provisional
        record (``EMPTY_ONCE``: held for TODAY_TTL_SECONDS, then asked again, also after a restart) and only a SECOND
        empty answer, on a read after the first one's TTL, is the permanent KITE_EMPTY. An empty answer of the same
        evening or night is not recorded at all: it is asked again."""
        records = {day: r for day, r in history_gaps.note_answers(interval, whole_days(interval, span), set(),
                                                                   self._now()).items()
                   if history_gaps.settled_empty(interval, date.fromisoformat(day), r)}
        if not records:
            self.counters["empty_not_stored"] += 1
            return
        wall = self._wall()
        for day in list(records):
            d = date.fromisoformat(day)
            old = self._pieces.get(base + (d,))
            if (old is not None and not old.candles and old.settled < old.hi
                    and wall - old.fetched_at >= TODAY_TTL_SECONDS):
                self._put(base + (d,), empty_piece(d, wall), batch)          # the second empty answer: final
                self._count(caller, "empty_recorded")
            else:
                records[day] = {**records[day], "state": EMPTY_ONCE}
                self._put(base + (d,), provisional_empty_piece(d, wall), batch)
                self._count(caller, "empty_once")
        if self.disk is not None:
            try:
                self.disk.pool.submit(self.disk._counted, self.disk.save_asked, base, records)
            except RuntimeError:                        # the writer is shut down (process exit): memory only
                self.counters["disk_errors"] += 1

    # -- windows with ambiguous edges (exact key, T-1173 rules) -----------------------------------------------------
    def _exact_policy(self, interval: str, end: datetime) -> float | None | bool:
        now = naive_ist(self._now())
        if interval not in INTERVALS:
            return False
        grace = timedelta(seconds=HISTORY_COMPLETE_GRACE_SECONDS)
        if last_bar_open(interval, end) + bar_step(interval) + grace > now:
            return False
        return TODAY_TTL_SECONDS if end.date() >= now.date() else None

    def _exact_drop(self, key: tuple) -> None:
        entry = self._exact.pop(key, None)
        if entry is not None:
            self._exact_candles -= len(entry[1])
        n = self._batch_exact.pop(key, None)
        if n is not None:
            self._batch_exact_candles -= n

    def _exact_put(self, key: tuple, expires: float | None, candles: list, batch: bool) -> None:
        """Hold one exact window. Owner 16 Nov 2026 (audit 17 Nov, Sat 14 Nov: one orchestrator minute series asked of
        Kite 54 times while the near-ATM band backfill ran; the band's windows are all exact: ``to`` 16:00 is a minute
        bar open): a batch caller's window goes to a small pool of its own (MAX_BATCH_EXACT_*, least recently used
        first), so ~1,000 of them a run no longer push every interactive window out; the interactive bounds count the
        other windows only."""
        if len(candles) > (MAX_BATCH_EXACT_CANDLES if batch else self.max_exact_candles):
            return
        self._exact_drop(key)
        self._exact[key] = (expires, candles)
        self._exact_candles += len(candles)
        if batch:
            self._batch_exact[key] = len(candles)
            self._batch_exact_candles += len(candles)
            while len(self._batch_exact) > MAX_BATCH_EXACT_ENTRIES or self._batch_exact_candles > MAX_BATCH_EXACT_CANDLES:
                self._exact_drop(next(iter(self._batch_exact)))
                self.counters["exact_evicted"] += 1
            return
        while (len(self._exact) - len(self._batch_exact) > MAX_EXACT_ENTRIES
               or self._exact_candles - self._batch_exact_candles > self.max_exact_candles):
            self._exact_drop(next(k for k in self._exact if k not in self._batch_exact))
            self.counters["exact_evicted"] += 1
            self._evicted("history_exact_candles", "The history cache's exact windows reached their memory bound (%d "
                          "candles): the least recently used leave memory and are asked again when read",
                          self.max_exact_candles)

    async def _exact_get(self, key: tuple, interval: str, end: datetime, fetch, caller: str,
                         record: dict | None = None) -> list:
        self.counters["exact_window"] += 1
        entry = self._exact.get(key)
        if entry is not None:
            expires, candles = entry
            if expires is None or self._wall() < expires:
                self._exact.move_to_end(key)
                if key in self._batch_exact:
                    self._batch_exact.move_to_end(key)
                self.counters["exact_hits"] += 1
                self._outcome(caller, "hits", record)
                return list(candles)
            self._exact_drop(key)
        rank = lane_rank(caller)
        task, lane = self._exact_inflight.get(key, (None, rank))
        if (task is not None and lane <= rank and not task.done()
                and task.get_loop() is asyncio.get_running_loop()):
            self._outcome(caller, "coalesced", record)
        else:
            self._outcome(caller, "misses", record)
            self._count(caller, "upstream_calls")
            policy = self._exact_policy(interval, end)

            async def run():
                try:
                    candles = list(await fetch(key[2], key[3]))
                except BaseException:
                    self._count(caller, "upstream_errors")
                    raise
                if policy is not False and candles:
                    self._exact_put(key, None if policy is None else self._wall() + policy, candles,
                                    caller in BATCH_CALLERS)
                return candles
            task = asyncio.ensure_future(run())
            self._exact_inflight[key] = (task, rank)

            def _done(t, key=key):
                if (self._exact_inflight.get(key) or (None,))[0] is t:
                    self._exact_inflight.pop(key, None)
                if not t.cancelled():
                    t.exception()
            task.add_done_callback(_done)
        return list(await asyncio.shield(task))
