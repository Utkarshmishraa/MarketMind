"""T-2943 / T-2984: free glibc memory goes back to the system, and a process can say which memory it holds.

A Python service's large strings and bodies (over 512 bytes) live in glibc's heap. Freed space stays with the process as
long as anything younger sits above it, so resident memory follows the worst moment of the day, not what is in use now.
``malloc_trim(0)`` returns every free page of every arena (it releases the GIL through ctypes). Synthetic churn, 30 threads,
JSON bodies with 1-in-200 survivors: 206 MB -> 137 MB on default arenas, 185 MB -> 62 MB with MALLOC_ARENA_MAX=2.
Changes no value anywhere; technical, no trading value. Elsewhere than glibc: nothing is trimmed.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time

_log = logging.getLogger(__name__)
PERIODIC_SECONDS = 60.0   # how often a service with no pass of its own trims (technical, no trading value)


def _load_libc():
    try:
        return ctypes.CDLL("libc.so.6")
    except OSError:
        return None


_LIBC = _load_libc()


def rss_kb() -> dict:
    """{rss, anon, file, threads} of this process (memory in KB) from /proc/self/status; {} where there is none."""
    wanted = {"VmRSS": "rss", "RssAnon": "anon", "RssFile": "file", "Threads": "threads"}
    out: dict = {}
    try:
        with open("/proc/self/status", encoding="ascii") as handle:
            for line in handle:
                name, _, rest = line.partition(":")
                if name in wanted:
                    out[wanted[name]] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        return {}
    return out


CGROUP_ROOT = "/sys/fs/cgroup"


def _read_int(path: str) -> int | None:
    try:
        with open(path, encoding="ascii") as handle:
            return int(handle.read().strip())
    except (OSError, ValueError):
        return None


def cgroup_mb(root: str = CGROUP_ROOT) -> dict:
    """T-4228: the container's own memory count in MB, the figure the kernel's limit and ``docker stats`` work on (cgroup v2,
    else v1); {} where there is no cgroup. ``cgroup_total_mb`` is everything charged to the container, page cache included;
    ``cgroup_working_set_mb`` is that minus the inactive file pages (what the kernel drops first, and the number ``docker
    stats`` shows); ``cgroup_anon_mb`` / ``cgroup_file_mb`` / ``cgroup_shmem_mb`` / ``cgroup_kernel_mb`` say what it is made
    of. ``cgroup_unreclaimable_mb`` is the total minus the file pages the kernel can drop (file pages that are not shared
    memory): what the kernel's out-of-memory kill is decided on, because it reclaims clean page cache first and kills
    only when nothing reclaimable is left. A process's resident set (``rss_kb``) misses the cache of files it read and the
    kernel's own memory for it."""
    total = _read_int(f"{root}/memory.current")
    stat_path, prefix = f"{root}/memory.stat", ""
    if total is None:
        total = _read_int(f"{root}/memory/memory.usage_in_bytes")
        stat_path, prefix = f"{root}/memory/memory.stat", "total_"
    if total is None:
        return {}
    stat: dict[str, int] = {}
    try:
        with open(stat_path, encoding="ascii") as handle:
            for line in handle:
                name, _, value = line.partition(" ")
                try:
                    stat[name] = int(value)
                except ValueError:
                    continue
    except OSError:
        pass

    def pick(*names: str) -> int:
        for name in names:
            for key in (prefix + name, name):
                if key in stat:
                    return stat[key]
        return 0
    mb = 1048576.0
    inactive = pick("inactive_file")
    reclaimable = max(pick("file", "cache") - pick("shmem"), 0)
    return {"cgroup_total_mb": round(total / mb, 1), "cgroup_working_set_mb": round(max(total - inactive, 0) / mb, 1),
            "cgroup_unreclaimable_mb": round(max(total - reclaimable, 0) / mb, 1),
            "cgroup_anon_mb": round(pick("anon", "rss") / mb, 1), "cgroup_file_mb": round(pick("file", "cache") / mb, 1),
            "cgroup_inactive_file_mb": round(inactive / mb, 1), "cgroup_shmem_mb": round(pick("shmem") / mb, 1),
            "cgroup_kernel_mb": round(pick("kernel", "slab") / mb, 1)}


def trim() -> dict:
    """Give free glibc memory back to the system (from a worker thread). What it did: {"trim_ms", "trim_freed_mb"};
    {} when this C library cannot. Never raises."""
    if _LIBC is None:
        return {}
    before = rss_kb().get("rss")
    began = time.perf_counter()
    try:
        _LIBC.malloc_trim(0)
    except (AttributeError, OSError) as exc:
        _log.warning("memory_trim_failed error=%s", type(exc).__name__)
        return {}
    ms = (time.perf_counter() - began) * 1e3
    after = rss_kb().get("rss")
    freed = round((before - after) / 1024, 1) if before is not None and after is not None else None
    return {"trim_ms": round(ms, 1), "trim_freed_mb": freed}


class _MallInfo2(ctypes.Structure):
    _fields_ = [(name, ctypes.c_size_t) for name in ("arena", "ordblks", "smblks", "hblks", "hblkhd", "usmblks",
                                                     "fsmblks", "uordblks", "fordblks", "keepcost")]


def malloc_mb() -> dict:
    """glibc's own count in MB: in use, free but held, and large blocks on their own mappings; {} when unavailable
    (mallinfo2 needs glibc 2.33; the service images have 2.36). Python's small objects are outside it."""
    try:
        fn = _LIBC.mallinfo2
    except AttributeError:
        return {}
    fn.restype = _MallInfo2
    info = fn()
    return {"malloc_used_mb": round(info.uordblks / 1e6, 1), "malloc_free_mb": round(info.fordblks / 1e6, 1),
            "malloc_mapped_mb": round(info.hblkhd / 1e6, 1)}


def sqlite_mb() -> dict:
    """T-3062: all the memory SQLite holds in this process, in MB (page caches of every pooled connection, statements):
    one connection per thread per database, up to 2 MB of pages each, read by SQLite's own counter. {} where the Python
    build's SQLite library cannot be opened by name (the images and the WSL environment can)."""
    try:
        fn = ctypes.CDLL("libsqlite3.so.0").sqlite3_memory_used
    except (OSError, AttributeError):
        return {}
    fn.restype = ctypes.c_int64
    return {"sqlite_mb": round(fn() / 1e6, 1)}


def sqlite_soft_heap_limit(limit_bytes: int | None = None) -> int | None:
    """T-4043: SQLite's soft heap limit for the whole process (sqlite3_soft_heap_limit64,
    https://sqlite.org/c3ref/hard_heap_limit64.html: global, all connections together; past it SQLite frees page caches it
    can). Sets it when ``limit_bytes`` is given (0 = no limit); returns the limit in force, bytes, or None where the library
    cannot be opened by name (the images and the WSL environment can)."""
    try:
        fn = ctypes.CDLL("libsqlite3.so.0").sqlite3_soft_heap_limit64
    except (OSError, AttributeError):
        return None
    fn.restype, fn.argtypes = ctypes.c_int64, [ctypes.c_int64]
    if limit_bytes is not None:
        fn(int(limit_bytes))
    return int(fn(-1))


def start_periodic(seconds: float, name: str, after=None) -> threading.Event:
    """A service with no pass of its own: one daemon thread trims every ``seconds`` until the returned event is set.
    T-4043: ``after`` (optional, no arguments) is called once after each trim, on that thread; an error in it is logged
    and never stops the thread. A service whose follow-up work belongs on its event loop hands it over there."""
    stop = threading.Event()

    def run() -> None:
        while not stop.wait(seconds):
            trim()
            if after is not None:
                try:
                    after()
                except Exception as exc:  # noqa: BLE001 - the periodic thread never stops on a follow-up's error
                    _log.warning("memory_trim_follow_up_failed error=%s", type(exc).__name__)
    threading.Thread(target=run, name=f"{name}-memory-trim", daemon=True).start()
    return stop
