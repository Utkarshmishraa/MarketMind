"""T-3013 / T-2943: one line per ideas pass on disk, with its stage durations and a cheap heap gauge.

Live 5 Nov 2026 the slow pass grew from ~50 s to ~170 s through the session (budget 150 s) and the ideas process grew
~130 MB/h (473 -> 1502 MB, 07:08-15:12 IST, Python heap). The in-memory timeliness block resets on a restart and keeps
only the last pass, so nothing showed WHICH stage grew. Each pass now appends one JSON line to
``<decisions state folder>/pass-timings/<IST session>.jsonl``: lane, wall seconds, per-stage seconds (stage_timing laps
of that pass; lanes that run side by side each carry their own wall time, and the ``*_s`` totals inside them add up
the work done in every task of the pass), counts, and the heap gauge (the sizes of the long-lived containers, the
process RSS, the collector's counts and frozen objects; tracemalloc's traced size only when the process was started
with Python's own PYTHONTRACEMALLOC=1, off by default: it slows every allocation). Files older than ``KEEP_DAYS`` are deleted on the first write of a
day. Measurement only: nothing is decided from it, and a failed write never fails a pass (one warning).
"""
from __future__ import annotations

import gc
import json
import logging
import os
import sys
import tracemalloc
from datetime import date
from pathlib import Path

from shared.observability.suppressed import log_suppressed

PASS_TIMINGS_DIR = "pass-timings"
KEEP_DAYS = 10          # technical retention of the per-pass lines (no trading value)

_log = logging.getLogger(__name__)
_pruned: set[str] = set()   # folders already pruned today ("<folder>|<day>")


def _rss_mb() -> float | None:
    """Resident set size of this process in MB from /proc (Linux, the container); None elsewhere."""
    try:
        with open("/proc/self/statm", encoding="ascii") as handle:
            pages = int(handle.read().split()[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / 1e6, 1)
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def _lru_size(fn) -> int | None:
    info = getattr(fn, "cache_info", None)
    return info().currsize if info is not None else None


def _lru_rates(fn) -> dict:
    info = getattr(fn, "cache_info", None)
    return {"contexts_hits": info().hits, "contexts_misses": info().misses} if info is not None else {}


def heap_gauge(service) -> dict:
    """The sizes of what an ideas process keeps between passes. len() / counters only (no walk of the heap)."""
    from ideas import memory_policy
    from ideas.ideas import equity, liquidity
    from shared.contracts import slot_volume   # T-3503: the usual-volume slots moved here from ideas.ideas.rvol
    from shared import memory_trim
    cache = service.cache.stats()
    store = service.store
    gauge = {
        "rss_mb": _rss_mb(),
        "bar_series": cache["series"], "bars": cache["bars"],
        "bar_pending_ops": len(getattr(service.cache, "_ops", ())),
        "slow_seen": len(service._slow_seen),
        "prev_contexts": len(service._prev), "latencies": len(service._latencies),
        "events_memo": len(getattr(store, "_events_memo", ()) or ()),
        "liquidity_cache": len(liquidity.CACHE), "liquidity_chains": liquidity.chains_held(),
        "contexts_lru": _lru_size(equity._contexts), "session_slots_lru": _lru_size(slot_volume._session_slots),
        "gc_counts": list(gc.get_count()),
        "gc_frozen": gc.get_freeze_count(),   # T-2677 freezes: frozen cyclic garbage is never reclaimed
        # T-2943 / T-3062: which memory it is. Process: anonymous vs file-backed, threads. Allocators: glibc's used /
        # free / own mappings; Python's small objects are the rest of the anonymous part (blocks = their count).
        # Container: the file cache the docker stats number also counts. Memo: hits and misses of the daily contexts.
        "py_blocks": sys.getallocatedblocks(),
        **{f"proc_{k}": v for k, v in memory_trim.rss_kb().items()},
        **memory_trim.malloc_mb(), **memory_trim.sqlite_mb(), **memory_policy.cgroup_mb(), **_lru_rates(equity._contexts),
    }
    if tracemalloc.is_tracing():
        current, peak = tracemalloc.get_traced_memory()
        gauge.update(traced_mb=round(current / 1e6, 1), traced_peak_mb=round(peak / 1e6, 1))
    return gauge


def heap_or_marker(service) -> dict:
    """The heap gauge, or (T-3542) when it fails ``{"gauge_error": <error type>}`` on the pass line plus one logged
    ``idea_pass_heap_gauge_failed`` (shared.observability). 14 Nov 2026 an ImportError of a moved module left every
    pass line without its gauge and logged nothing. Measurement never fails a pass."""
    try:
        return heap_gauge(service)
    except Exception as exc:  # noqa: BLE001 - measurement never fails a pass; logged and marked
        return {"gauge_error": log_suppressed("idea_pass_heap_gauge_failed", exc)}


def append(folder: Path, session: date, row: dict) -> None:
    """One JSON line for ``session`` (worker thread: file I/O). Prunes the folder's old files once per day."""
    folder.mkdir(parents=True, exist_ok=True)
    day = session.isoformat()
    mark = f"{folder}|{day}"
    if mark not in _pruned:
        _pruned.add(mark)
        for old in folder.glob("*.jsonl"):
            try:
                if (session - date.fromisoformat(old.stem)).days > KEEP_DAYS:
                    old.unlink()
            except (ValueError, OSError):
                continue
    with open(folder / f"{day}.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, separators=(",", ":"), default=str) + "\n")


def read(folder: Path, session: date) -> list[dict]:
    """The lines of ``session`` (tests, a live check); [] when none were written."""
    path = folder / f"{session.isoformat()}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def safe_append(folder: Path | None, session: date, row: dict) -> None:
    if folder is None:
        return
    try:
        append(folder, session, row)
    except Exception as exc:  # noqa: BLE001 - measurement never fails a pass
        _log.warning("idea_pass_record_failed error=%s", type(exc).__name__)
