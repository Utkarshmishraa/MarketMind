"""T-3062: what the ideas process keeps with no end date has a bound, and the pass line says what SQLite and the chains hold.

Old code: liquidity.CACHE, aiad_validation's cooldown keys and journal's shown-card keys only ever grew until the night rest
(plain dict / set), and nothing named the memory SQLite holds (one connection per thread per database, up to 2 MB of pages
each). Synthetic keys, no network, nothing reads the clock."""
from __future__ import annotations

import sqlite3

from ideas import aiad_validation, memory_policy
from ideas.ideas import journal, liquidity, pass_record
from ideas.tests.test_t3013_slow_pass_growth import _service
from shared import memory_trim


def test_a_bounded_dict_forgets_the_entry_written_longest_ago():
    kept = memory_policy.BoundedDict(3)
    for key in "abc":
        kept[key] = key
    assert kept["a"] == "a"          # a read does not make an entry newer ...
    kept["b"] = "again"              # ... a write does
    kept["d"] = "d"
    assert list(kept) == ["c", "b", "d"] and kept["b"] == "again"


def test_the_process_wide_memories_with_no_end_date_are_bounded(monkeypatch):
    for memory, limit in ((liquidity.CACHE, memory_policy.LIQUIDITY_CACHE_MAX),
                          (aiad_validation._recent, memory_policy.SEEN_KEYS_MAX),
                          (journal._shown, memory_policy.SEEN_KEYS_MAX)):
        assert isinstance(memory, memory_policy.BoundedDict) and memory.max_entries == limit
    monkeypatch.setattr(liquidity.CACHE, "max_entries", 8)
    liquidity.CACHE.clear()
    try:
        for n in range(20):
            liquidity.CACHE[f"http://x|quote|C{n}"] = (float(n), None)
        assert len(liquidity.CACHE) == 8 and "http://x|quote|C19" in liquidity.CACHE
    finally:
        liquidity.CACHE.clear()


def test_the_chains_held_are_counted_apart_from_quotes():
    liquidity.CACHE.clear()
    try:
        for key in ("b|quote|X", "b|live|X", "b|health", "b|NIFTY|", "b|TCS|2026-11-24"):
            liquidity.CACHE[key] = (0.0, None)
        assert liquidity.chains_held() == 2
    finally:
        liquidity.CACHE.clear()


def test_sqlite_mb_reads_sqlite_own_counter(tmp_path):
    before = memory_trim.sqlite_mb()
    if not before:   # no libsqlite3 by that name on this machine: {} is the promise, and the pass line simply omits it
        return
    conn = sqlite3.connect(tmp_path / "big.sqlite3")
    conn.execute("CREATE TABLE t (a BLOB)")
    conn.executemany("INSERT INTO t VALUES (?)", [(b"x" * 4000,) for _ in range(400)])
    conn.commit()
    conn.execute("SELECT count(*), sum(length(a)) FROM t").fetchone()
    assert memory_trim.sqlite_mb()["sqlite_mb"] > before["sqlite_mb"]   # about 1.6 MB of pages now in the page cache
    conn.close()


def test_the_pass_line_carries_both_new_gauges(tmp_path, monkeypatch):
    service, _kite, _names = _service(tmp_path, monkeypatch)
    monkeypatch.setattr(memory_trim, "sqlite_mb", lambda: {"sqlite_mb": 12.5})
    heap = pass_record.heap_gauge(service)
    assert heap["sqlite_mb"] == 12.5 and heap["liquidity_chains"] == liquidity.chains_held()
    assert service.pass_log_dir.name == pass_record.PASS_TIMINGS_DIR
