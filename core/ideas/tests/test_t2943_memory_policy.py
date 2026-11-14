"""T-2943 / T-2917 / T-3062: the live ideas process's memory bounds (ideas.memory_policy).

Old code (live 6 Nov 2026): the daily-contexts memo kept 512 entries, ~665 KB each at 312 daily bars (349 MB, 320k objects
the collector walks); asyncio's worker pool followed the HOST's cpu count (26 threads on the 22-CPU VM, each with its own
SQLite connections); a pooled connection kept 128 prepared statements; free glibc memory stayed with the process; and
the pass line could not say which memory the container's number was.
Synthetic bars, no network, fixed session dates; nothing here reads the clock."""
from __future__ import annotations

import asyncio
import gc
import random
import sqlite3
import threading
import tracemalloc
from datetime import datetime, timedelta

import pytest

from ideas import memory_policy
from ideas.ideas import equity, pass_record
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.tests.fake_kite import SESSION, at_ist
from ideas.tests.test_t3013_slow_pass_growth import _service
from shared import memory_trim
from shared.observability import sqlite_pool


def _daily(seed: int, count: int = 120) -> list[Bar]:
    rng, day, price, out = random.Random(seed), datetime(2025, 1, 1, tzinfo=IST), 100.0 + seed, []
    for i in range(count):
        price *= 1 + rng.gauss(0, 0.01)
        out.append(Bar(day + timedelta(days=i), price * 0.99, price * 1.01, price * 0.98, price, 1000.0 + i))
    return out


@pytest.fixture
def bounded(monkeypatch):
    monkeypatch.setattr(equity, "_contexts", equity._contexts)   # the test's replacement ends with the test
    memory_policy.bound_daily_contexts()
    equity._contexts.cache_clear()
    yield
    equity._contexts.cache_clear()


def test_the_live_contexts_memo_keeps_far_less_memory_for_a_universe_of_symbols(bounded):
    gc.collect()
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        for n in range(200):
            equity.daily_contexts(f"S{n}", _daily(n), 20, 0.05)
        gc.collect()
        held = tracemalloc.get_traced_memory()[0] - base
    finally:
        tracemalloc.stop()
    assert equity._contexts.cache_info().currsize == memory_policy.LIVE_CONTEXTS
    # 200 symbols x 120 bars: ~52 MB kept by the 512-entry memo, ~17 MB by this one
    assert held < 30_000_000


def test_the_smaller_memo_gives_the_same_contexts_and_still_reuses_a_repeated_symbol(bounded):
    bars = _daily(1)
    pure = equity._contexts.__wrapped__("A", tuple(bars), 20, 0.05)
    assert equity.daily_contexts("A", bars, 20, 0.05) == list(pure)
    assert equity.daily_contexts("A", bars, 20, 0.05) == list(pure)
    assert equity._contexts.cache_info().hits == 1 and equity._contexts.cache_info().misses == 1
    memory_policy.bound_daily_contexts()                         # a second start keeps the memo it has
    assert equity._contexts.cache_info().currsize == 1


def test_worker_threads_do_not_follow_the_host_cpu_count(monkeypatch):
    monkeypatch.setattr("os.cpu_count", lambda: 64)              # default pool here: 32 threads
    names: set[str] = set()
    gate = threading.Barrier(memory_policy.WORKER_THREADS)

    def work():
        names.add(threading.current_thread().name)
        try:
            gate.wait(timeout=0.5)
        except threading.BrokenBarrierError:
            pass

    async def run():
        memory_policy.pin_worker_threads()
        await asyncio.gather(*(asyncio.to_thread(work) for _ in range(40)))
    asyncio.run(run())
    assert len(names) == memory_policy.WORKER_THREADS and all(n.startswith("ideas-worker") for n in names)


def test_a_pooled_connection_keeps_a_small_statement_cache(tmp_path, monkeypatch):
    real, asked = sqlite3.connect, []

    def spy(*args, **kwargs):
        asked.append(kwargs.get("cached_statements"))
        return real(*args, **kwargs)
    monkeypatch.setattr(sqlite3, "connect", spy)
    with sqlite_pool.pooled_connection(tmp_path / "a.sqlite3") as conn:
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    assert asked == [sqlite_pool.CACHED_STATEMENTS] and sqlite_pool.CACHED_STATEMENTS < 128
    sqlite_pool.close_all()


def test_trim_says_what_it_did_and_does_nothing_without_glibc(monkeypatch):
    done = memory_trim.trim()
    if memory_trim._LIBC is not None:
        assert done["trim_ms"] >= 0 and "trim_freed_mb" in done
    monkeypatch.setattr(memory_trim, "_LIBC", None)
    assert memory_trim.trim() == {}


def test_a_service_with_no_pass_trims_on_its_own_thread_until_stopped(monkeypatch):
    done = threading.Event()
    monkeypatch.setattr(memory_trim, "trim", lambda: done.set() or {})
    stop = memory_trim.start_periodic(0.001, "test")
    assert done.wait(5)
    stop.set()


def test_the_container_split_is_read_from_its_memory_stat(tmp_path):
    stat = tmp_path / "memory.stat"
    stat.write_text("anon 500000000\nfile 300000000\nkernel 1\nactive_file 200000000\ninactive_file 100000000\n")
    assert memory_policy.cgroup_mb(str(stat)) == {"cg_anon_mb": 500.0, "cg_file_mb": 300.0, "cg_active_file_mb": 200.0,
                                                  "cg_inactive_file_mb": 100.0}
    assert memory_policy.cgroup_mb(str(tmp_path / "none")) == {}


def test_every_pass_trims_and_its_line_names_the_kinds_of_memory(tmp_path, monkeypatch):
    service, _, _ = _service(tmp_path, monkeypatch, symbols=2)
    trims = []
    monkeypatch.setattr(memory_trim, "trim", lambda: trims.append(1) or {"trim_ms": 1.5, "trim_freed_mb": 7.0})
    monkeypatch.setattr(memory_policy, "cgroup_mb", lambda: {"cg_anon_mb": 5.0, "cg_file_mb": 6.0})
    monkeypatch.setattr(memory_trim, "malloc_mb", lambda: {"malloc_used_mb": 1.0, "malloc_free_mb": 2.0,
                                                           "malloc_mapped_mb": 3.0})
    monkeypatch.setattr(memory_trim, "rss_kb", lambda: {"rss": 9, "anon": 8, "file": 1, "threads": 4})
    now = at_ist(SESSION, "11:00")
    asyncio.run(service._record_pass("slow", now, SESSION, 1.0, {}, {}))
    heap = pass_record.read(service.pass_log_dir, SESSION)[0]["heap"]
    assert trims == [1] and heap["trim_freed_mb"] == 7.0 and heap["trim_ms"] == 1.5
    assert {"py_blocks", "contexts_hits", "contexts_misses"} <= set(heap)
    assert (heap["proc_anon"], heap["proc_threads"], heap["cg_file_mb"], heap["malloc_free_mb"]) == (8, 4, 6.0, 2.0)
    service.pass_log_dir = None                                  # no pass line: the memory still goes back
    asyncio.run(service._record_pass("fast", now, SESSION, 1.0, {}, {}))
    assert trims == [1, 1]
