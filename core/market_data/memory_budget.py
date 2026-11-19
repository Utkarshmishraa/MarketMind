"""T-4076: one memory budget for every cache market-data holds, and what each holds now (/health ``memory``).

Live 17-18 Nov 2026: market-data at 550 of its 640 MB (then 465 and 408 MB) with each cache bounded on its own and no
view of which one held the memory. Each cache below has a cap (a row, candle or entry count) and a weight per entry
MEASURED with tracemalloc on Python 3.11 (core/market_data/tests/test_t4076_memory_budget.py measures every weight
again and fails when one drifts, and checks that the caps times the weights plus the measured baseline fit the
container's memory limit in deploy/docker/compose.yaml with headroom). /health lists each cache's entries and an
estimated MB from these weights, so the System page can show what holds the memory. Technical, no trading value.
"""
from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from market_data.options import IST   # the one IST zone
from shared import memory_trim

_log = logging.getLogger(__name__)

# Bytes one entry holds, tracemalloc on Python 3.11.18 (test_t4076_memory_budget measures each again; rounded up).
# UNCALIBRATED technical weights, no trading value.
BYTES_PER_ENTRY = {
    "history_candles": 400,        # a held candle of a day piece (Kite's JSON list, its parsed open, the piece's share)
    "history_exact_candles": 320,  # a held candle of an exact window (kept whole, no parsed opens)
    "history_empty_pieces": 720,   # an empty day piece (a day Kite had nothing for) and its keys
    "history_loaded_keys": 400,    # one 'already looked up on disk' key (token, interval, oi, day)
    "snapshot_day_rows": 620,      # one held option-leg row of a snapshot day read
    "chains": 150_000,             # one held option chain build (41 strikes, both sides)
    "option_quotes": 7_000,        # one held option-quote body (Kite's five-level depth)
    "rest_quotes": 5_800,          # one held /quotes REST body
    "kite_quote_cache": 5_800,     # one Kite /quote body in the client's 1.5 s cache
    "instrument_rows": 620,        # one row of a held Kite instrument list (equal strings shared, T-4076)
}
# The process with its imports and nothing cached, MB: RSS measured in a fresh interpreter after importing the service
# (test_t4076_memory_budget measures it again). UNCALIBRATED technical value, no trading value.
BASELINE_MB = 60.0
# Rows of every held Kite instrument list together (NFO ~90,000 on 18 Nov 2026, BFO, NSE): a fixed share, not a
# bound; /health shows the rows actually held. UNCALIBRATED technical value, no trading value.
INSTRUMENT_ROWS_BUDGET = 150_000
# The caps' total plus the baseline may use at most this share of the container limit: the rest is glibc's free-but-held
# pages (memory_trim), request bodies in flight and Python's own overhead. UNCALIBRATED technical bound.
FIT_SHARE = 0.85
# T-4043 (live 19 Nov, build a85f0aa3: 301 MB at 09:04 -> 473 MB at 13:05 of 640, +60 MB an hour with no plateau, 493 MB
# resident at 13:16, while every cache was inside its own cap): the caps' 503 MB left 137 MB for everything the caps do not
# see, and SQLite's page caches alone took up to 58 MB of that (measured: 26 worker threads, each with its own
# connection and a page cache of up to 2 MB, 58.4 MB by SQLite's own counter; the pool is min(32, host CPUs + 4) threads,
# 26 on the 22-CPU VM). The caps' sum is a design total, not a reading, so three more rules hold the process in:
# 1. SQLite's soft heap limit (``limit_sqlite_heap``): ALL SQLite memory in the process together stays at this size
#    (measured on the same load: 16.0 MB, the resident set 142 -> 110 MB); a page evicted is read again from the file.
SQLITE_HEAP_MB = 16
# 2. The worker pool behind ``asyncio.to_thread`` is pinned (as ideas pinned its own, T-2943): no longer the host's CPU count.
WORKER_THREADS = 16
# 3. The governor (``govern``): the measured resident set at or over SHED_SHARE of the container limit makes every cache
#    that can be rebuilt (held day rows, history bars) drop to SHED_KEEP of its cap, then free memory goes back to the
#    system; at most one shed per SHED_COOLDOWN_S. UNCALIBRATED technical bounds, no trading value; the share leaves
#    the headroom a minute of reads needs.
SHED_SHARE = 0.80
RELAX_SHARE = 0.65   # under this share the caches may fill to their caps again
SHED_KEEP = 0.5
SHED_COOLDOWN_S = 180.0
CGROUP_LIMIT_FILES = ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes")
# What the governor did since start, for /health ``memory.governor`` (keys starting with _ are private).
# T-4228: ``last_rss_mb`` is the figure the governor acted on: the larger of the process's resident set and the container's
# unreclaimable memory (``basis`` says which); ``last_cgroup_mb`` is the container's unreclaimable memory alone.
GOVERNOR: dict = {"sheds": 0, "last_shed": None, "released_mb": 0.0, "last_rss_mb": None, "limit_mb": None,
                  "last_cgroup_mb": None, "basis": None, "_at": None, "_noted_at": None}
# T-4228: how often the governor says, in one line, that the container is near its limit with nothing it can let go of.
UNSHEDDABLE_NOTE_S = 1800.0


def _caps() -> dict[str, int]:
    """Every cache's cap (entries), read from the owning modules so a changed cap changes the budget."""
    from market_data import chain, history_days, kite, snapshots
    return {"history_candles": history_days.MAX_MEMORY_CANDLES,
            "history_exact_candles": history_days.MAX_EXACT_CANDLES + history_days.MAX_BATCH_EXACT_CANDLES,
            "history_empty_pieces": history_days.MAX_EMPTY_PIECES,
            "history_loaded_keys": history_days.MAX_LOADED_KEYS,
            "snapshot_day_rows": snapshots.DAY_READ_MAX_ROWS,
            "chains": chain.MAX_HELD_CHAINS,
            "option_quotes": chain.OPTION_QUOTE_HARD_MAX,
            "rest_quotes": chain.REST_BODIES_MAX,
            "kite_quote_cache": kite.QUOTE_CACHE_PRUNE_AT,
            "instrument_rows": INSTRUMENT_ROWS_BUDGET}


def budget_mb() -> dict:
    """Each cache's cap x its measured weight, MB, and the total with the baseline and SQLite's heap limit."""
    caps = _caps()
    per = {name: round(caps[name] * BYTES_PER_ENTRY[name] / 1e6, 1) for name in caps}
    return {"caches": per, "baseline_mb": BASELINE_MB, "sqlite_heap_mb": SQLITE_HEAP_MB,
            "total_mb": round(BASELINE_MB + SQLITE_HEAP_MB + sum(per.values()), 1)}


def limit_sqlite_heap(mb: float = SQLITE_HEAP_MB) -> int:
    """T-4043: SQLite's soft heap limit for the whole process (shared.memory_trim.sqlite_soft_heap_limit: global, all
    connections together): past it SQLite frees page caches of idle connections. Returns the limit now in force, bytes
    (0 = none, or SQLite's library cannot be opened by name). Never raises."""
    return memory_trim.sqlite_soft_heap_limit(int(mb * 1e6)) or 0


def pin_worker_threads(threads: int = WORKER_THREADS) -> None:
    """T-4043: the pool behind ``asyncio.to_thread`` for the running loop is ``threads`` wide whatever the host's CPU
    count (the loop's shutdown closes it)."""
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=threads, thread_name_prefix="market-data-worker"))


def container_limit_mb(paths=CGROUP_LIMIT_FILES) -> float | None:
    """The container's memory limit, MB (cgroup v2 / v1); None when there is none or it cannot be read."""
    for path in paths:
        try:
            with open(path, encoding="ascii") as handle:
                value = int(handle.read().strip())
        except (OSError, ValueError):
            continue
        if 0 < value < 1 << 50:            # "max" (v2) and the huge v1 default mean no limit
            return value / 1048576
    return None


def relieve(data, store, rss_mb: float | None, limit_mb: float | None, state: dict, now: float, *,
            share: float = SHED_SHARE, keep: float = SHED_KEEP, cooldown: float = SHED_COOLDOWN_S) -> dict | None:
    """One governor step: at or over ``share`` of the limit (and not within ``cooldown`` of the last shed) every
    rebuildable cache drops to ``keep`` of its cap and the shed is counted in ``state``. Returns what it did, or None."""
    state["last_rss_mb"], state["limit_mb"] = rss_mb, limit_mb
    days = getattr(getattr(getattr(data, "kite", None), "candle_cache", None), "shed", None)
    if rss_mb is not None and limit_mb and rss_mb < RELAX_SHARE * limit_mb and state.get("_pressure"):
        state["_pressure"] = False         # the pressure is over: the caches may fill to their caps again
        if days is not None:
            data.kite.candle_cache.relax()
        if store is not None and hasattr(store, "relax_day_reads"):
            store.relax_day_reads()
    if rss_mb is None or not limit_mb or rss_mb < share * limit_mb:
        return None
    if state.get("_at") is not None and now - state["_at"] < cooldown:
        return None
    state["_at"] = now
    candles = rows = 0
    if days is not None:
        candles = days(keep)
    if store is not None and hasattr(store, "shed_day_reads"):
        rows = store.shed_day_reads(keep)
    state["_pressure"] = True            # the caches are held at their new size until the resident set falls under RELAX_SHARE
    if not candles and not rows:
        return None                      # nothing left to let go: the memory is held elsewhere, no line, no count
    released = round((candles * BYTES_PER_ENTRY["history_candles"] + rows * BYTES_PER_ENTRY["snapshot_day_rows"]) / 1e6, 1)
    state["sheds"] += 1
    state["last_shed"] = datetime.now(IST).isoformat(timespec="seconds")
    state["released_mb"] = round(state["released_mb"] + released, 1)
    _log.warning("Market data memory is %.0f MB of its %.0f MB: the history bars and snapshot rows held in memory were "
                 "cut to half (about %.0f MB; they are read again from disk when asked)", rss_mb, limit_mb, released)
    return {"candles": candles, "rows": rows, "released_mb": released}


def measured_mb(rss_mb: float | None, cgroup: dict) -> tuple[float | None, str | None]:
    """T-4228: the figure the governor acts on, MB, and its basis. The kernel's out-of-memory kill is decided on the
    container's cgroup memory, not on the process's resident set (live 19 Nov 16:30: docker stats 593 of 640 MiB while the
    resident set read 289 MB, and the governor, which read only the resident set, saw nothing): the resident set misses the
    kernel's own memory for the container and shared memory. So it is the larger of the resident set and the cgroup's
    UNRECLAIMABLE memory (the total minus the clean page cache the kernel drops before it kills anything). The page cache
    itself is not governed: it fills the container's free memory by design, so a shed (which cannot free a cache page)
    would only keep the history and day-row caches at half size all day; it is reported (``docker stats`` shows it) and
    noted in the log. None when neither figure can be read."""
    kill = cgroup.get("cgroup_unreclaimable_mb")
    if rss_mb is None and kill is None:
        return None, None
    if kill is not None and (rss_mb is None or kill > rss_mb):
        return kill, "cgroup"
    return rss_mb, "rss"


def _note_pressure(state: dict, now: float, measured: float, limit: float, cgroup: dict, *, why: str) -> None:
    """One plain line, at most every UNSHEDDABLE_NOTE_S: the container's memory is at the shed share (by ``why``) and what
    it is made of, so the next reading is not a guess."""
    if state.get("_noted_at") is not None and now - state["_noted_at"] < UNSHEDDABLE_NOTE_S:
        return
    state["_noted_at"] = now
    _log.warning("Market data memory is %.0f MB of its %.0f MB%s: %.0f MB of program memory, %.0f MB of file cache, "
                 "%.0f MB of kernel memory", measured, limit, why,
                 cgroup.get("cgroup_anon_mb", 0.0), cgroup.get("cgroup_file_mb", 0.0), cgroup.get("cgroup_kernel_mb", 0.0))


async def govern_once(data, store, *, rss=lambda: memory_trim.rss_kb().get("rss"), limit=container_limit_mb,
                      clock=time.monotonic, cgroup=memory_trim.cgroup_mb) -> None:
    """One upkeep step on the event loop, every PERIODIC_SECONDS (the service's one periodic thread, shared.memory_trim,
    hands it over: api lifespan): the history file's one-time conversion off market, the memory governor, and free glibc
    memory back to the system after a shed. Never raises: an upkeep failure never stops the service."""
    try:
        days = getattr(getattr(data, "kite", None), "candle_cache", None)
        if days is not None:
            await days.upkeep()
        rss_kb = rss()
        group = cgroup() or {}
        used, basis = measured_mb(rss_kb / 1024 if rss_kb else None, group)
        limit_mb, now = limit(), clock()
        GOVERNOR["last_cgroup_mb"], GOVERNOR["basis"] = group.get("cgroup_unreclaimable_mb"), basis
        if relieve(data, store, used, limit_mb, GOVERNOR, now) is not None:
            await asyncio.to_thread(memory_trim.trim)
        elif used is not None and limit_mb and used >= SHED_SHARE * limit_mb:
            _note_pressure(GOVERNOR, now, used, limit_mb, group, why=" and no cache holds anything to let go")
        elif limit_mb and (group.get("cgroup_working_set_mb") or 0.0) >= SHED_SHARE * limit_mb:
            # what `docker stats` shows is over the share, but it is page cache the kernel drops: nothing to shed (T-4228)
            _note_pressure(GOVERNOR, now, group["cgroup_working_set_mb"], limit_mb, group,
                           why=" by docker stats, most of it file cache the kernel drops when it needs the room")
    except asyncio.CancelledError:
        raise
    except Exception as exc:   # noqa: BLE001
        _log.warning("market_data_upkeep_failed error=%s", type(exc).__name__)


def _entries(data, store) -> dict[str, int]:
    kite = getattr(data, "kite", None)
    days = getattr(kite, "candle_cache", None)
    held = days.memory_entries() if days is not None else {}
    held.update(data.memory_entries() if hasattr(data, "memory_entries") else {})
    if store is not None and hasattr(store, "memory_entries"):
        held.update(store.memory_entries())
    if kite is not None and hasattr(kite, "memory_entries"):
        held.update(kite.memory_entries())
    return held


def report(data, store=None) -> dict:
    """/health ``memory``: each cache's entries, cap and estimated MB (entries x measured weight), the process's
    resident memory and the budget of the caps. A cache that cannot be read is left out, never an error."""
    caps, held = _caps(), _entries(data, store)
    caches = [{"name": name, "entries": held[name], "cap": caps[name],
               "estimated_mb": round(held[name] * BYTES_PER_ENTRY[name] / 1e6, 1),
               "cap_mb": round(caps[name] * BYTES_PER_ENTRY[name] / 1e6, 1)}
              for name in BYTES_PER_ENTRY if name in held]
    caches.sort(key=lambda row: row["estimated_mb"], reverse=True)
    rss = memory_trim.rss_kb().get("rss")
    plan = budget_mb()
    process = {**memory_trim.rss_kb(), **memory_trim.malloc_mb(), **memory_trim.sqlite_mb(),   # rss/anon/file in kB
               **memory_trim.cgroup_mb()}      # T-4228: the container's total, what the kernel's limit counts
    return {"caches": caches, "estimated_mb": round(BASELINE_MB + sum(r["estimated_mb"] for r in caches), 1),
            "baseline_mb": BASELINE_MB, "budget_mb": plan["total_mb"],
            "rss_mb": round(rss / 1024, 1) if rss else None,
            # T-4043: what the caps do not see (SQLite pages, glibc, threads) and what the governor did
            "process": process, "sqlite_heap_limit_mb": SQLITE_HEAP_MB,
            "governor": {k: v for k, v in GOVERNOR.items() if not k.startswith("_")},
            "weights": "bytes per entry measured with tracemalloc (Python 3.11); an estimate, not a reading"}


def note_eviction(logged: dict, cache: str, today: date, message: str, *args) -> None:
    """One plain log line on a cache's first eviction of an IST day (``logged``: cache -> the day it was logged)."""
    if logged.get(cache) == today:
        return
    logged[cache] = today
    _log.info(message, *args)
