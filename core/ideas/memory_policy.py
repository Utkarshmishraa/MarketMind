"""T-2943 / T-2917 / T-3062: what the live ideas process keeps between passes, bounded by measurement. No value here
decides anything about an idea; these are technical bounds with no trading value. Decision support only.

Live 6 Nov 2026 the container rose 470 -> 1,052 MB in the 37 minutes after a restart while the collector's frozen objects
stayed flat (410-486k), so no list was growing. Measured on synthetic data (WSL, Python 3.11):

1. ``equity._contexts`` (T-1753 memo of the daily contexts): 665 KB per entry at 312 daily bars (1.9 KB per context plus
   the key's own 257 B per Bar), 349 MB and 320k tracked objects at its 512 entries, full within the first slow passes
   (that is most of the frozen objects read live). A build takes 1.2 ms, and a pass repeats a symbol close together, so
   the live process keeps ``LIVE_CONTEXTS`` entries (43 MB). ``equity.py`` keeps its own bound: it is an input of the backtest
   fingerprint (``backtest/core/gate_store.py``) and a backtest run wants every symbol kept; the same pure function
   with the same arguments gives the same contexts, so only how often it is rebuilt changes.
2. Worker threads: asyncio's default pool is min(32, cpus + 4) from the HOST's cpu count, not the container's limit (4):
   16 threads on the 12-CPU WSL VM, 26 from the 22-CPU restart of 5 Nov night (32 threads read live 6 Nov). Each keeps
   its own SQLite connection per database (``sqlite_pool``), each connection its page cache and statements. Pinned to
   ``WORKER_THREADS``, the number the service ran with until then, so it no longer depends on the machine.
3. Free memory glibc holds goes back after each pass (``shared.memory_trim``, called from the pass record).
"""
from __future__ import annotations

import asyncio
import functools
from concurrent.futures import ThreadPoolExecutor

LIVE_CONTEXTS = 64    # entries of the daily-contexts memo in the live process (measured above; equity.py: 512)
WORKER_THREADS = 16   # asyncio's default pool on the live VM until 5 Nov (12 CPUs + 4), now independent of the host


def bound_daily_contexts() -> None:
    """Replace the memo around the pure ``equity._contexts`` with a smaller one (service start, live process only)."""
    from ideas.ideas import equity
    pure = equity._contexts.__wrapped__
    if equity._contexts.cache_info().maxsize != LIVE_CONTEXTS:
        equity._contexts = functools.lru_cache(maxsize=LIVE_CONTEXTS)(pure)


def pin_worker_threads() -> None:
    """The pool behind ``asyncio.to_thread`` for the running loop (service start); the loop's shutdown closes it."""
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=WORKER_THREADS, thread_name_prefix="ideas-worker"))


def cgroup_mb(path: str = "/sys/fs/cgroup/memory.stat") -> dict:
    """The container's split in MB: anonymous and file cache. ``docker stats`` (the watchdog's memory series) counts active
    file cache as used, so a growing number there is not always this process's heap. {} outside a cgroup v2 container."""
    wanted = {"anon": "cg_anon_mb", "file": "cg_file_mb", "active_file": "cg_active_file_mb",
              "inactive_file": "cg_inactive_file_mb"}
    out: dict = {}
    try:
        with open(path, encoding="ascii") as handle:
            for line in handle:
                name, _, value = line.partition(" ")
                if name in wanted:
                    out[wanted[name]] = round(int(value) / 1e6, 1)
    except (OSError, ValueError):
        return {}
    return out
