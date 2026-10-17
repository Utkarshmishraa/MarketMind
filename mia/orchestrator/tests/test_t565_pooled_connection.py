"""T-565: Repository.connect() / TradeRepository.connect() keep one long-lived connection per database per thread,
with WAL + synchronous=NORMAL, so the WAL survives between calls; shutdown closes the connections cleanly.
Every test fails on the pre-T-565 helpers (new connection per call, synchronous=FULL, WAL deleted on close)."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from market_observability import sqlite_pool
from orchestrator.storage import Repository
from trade_tracker.storage import TradeRepository

MIA = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _clean_pool():
    sqlite_pool.close_all()
    yield
    sqlite_pool.close_all()


def _repo(tmp_path: Path) -> Repository:
    repo = Repository(tmp_path / "orch.sqlite3")
    with repo.connect() as c:
        c.execute("CREATE TABLE IF NOT EXISTS t (k INTEGER PRIMARY KEY, v TEXT)")
    return repo


def test_pragmas_synchronous_normal_and_wal(tmp_path):
    repo = _repo(tmp_path)
    with repo.connect() as c:
        assert c.execute("PRAGMA synchronous").fetchone()[0] == 1          # NORMAL (FULL = 2 before T-565)
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
        assert isinstance(c.execute("SELECT 1 AS one").fetchone(), sqlite3.Row)
    with repo.connect(busy_ms=500) as c:                                    # T-374 read paths keep their short wait
        assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 500
    with repo.connect() as c:
        assert c.execute("PRAGMA busy_timeout").fetchone()[0] == 30000


def test_tracker_pragmas_and_foreign_keys_unchanged(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    with repo.connect() as c:
        assert c.execute("PRAGMA synchronous").fetchone()[0] == 1
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 0          # the tracker never enabled FKs
        first = c
    with repo.connect() as c:
        assert c is first


def test_repeated_connect_in_one_thread_reuses_the_connection(tmp_path):
    repo = _repo(tmp_path)
    with repo.connect() as a:
        pass
    with repo.connect(busy_ms=500) as b:
        pass
    assert a is b


def test_different_threads_get_different_connections(tmp_path):
    repo = _repo(tmp_path)
    # T-812: one list per thread (the threads interleave) holding the connection objects themselves, so a finished
    # thread's connection cannot be freed and its id() reused by the other thread's.
    seen: dict[int, list] = {0: [], 1: []}

    def work(n):
        with repo.connect() as c:
            c.execute("INSERT INTO t (v) VALUES ('x')")
            seen[n].append(c)
            with repo.connect() as again:
                pass
        with repo.connect() as c2:
            seen[n].append(c2)

    with repo.connect() as mine:
        pass
    threads = [threading.Thread(target=work, args=(n,)) for n in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(s[0] is s[1] for s in seen.values())                         # each thread reuses its own
    assert len({id(seen[0][0]), id(seen[1][0]), id(mine)}) == 3             # but never shares across threads
    with repo.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 2


def test_wal_file_persists_between_calls(tmp_path):
    repo = _repo(tmp_path)
    wal = Path(str(repo.database_path) + "-wal")
    for i in range(3):
        with repo.connect() as c:
            c.execute("INSERT INTO t (v) VALUES (?)", (str(i),))
        assert wal.exists(), "WAL deleted after the call: the connection was closed"


def test_shutdown_closes_connections_and_checkpoints(tmp_path):
    repo = _repo(tmp_path)
    with repo.connect() as c:
        c.execute("INSERT INTO t (v) VALUES ('kept')")
    wal = Path(str(repo.database_path) + "-wal")
    assert wal.exists()
    assert sqlite_pool.close_all() >= 1
    with pytest.raises(sqlite3.ProgrammingError):
        c.execute("SELECT 1")
    assert not wal.exists()                                                 # last close checkpoints + removes the WAL
    assert sqlite_pool.open_count() == 0
    with repo.connect() as c2:                                              # usable again after close_all
        assert c2.execute("SELECT v FROM t").fetchone()[0] == "kept"


def test_process_exit_closes_cleanly(tmp_path):
    db = tmp_path / "exit.sqlite3"
    code = (
        "import sys, os; sys.path.insert(0, sys.argv[2])\n"
        "from pathlib import Path\n"
        "from orchestrator.storage import Repository\n"
        "r = Repository(Path(sys.argv[1]))\n"
        "with r.connect() as c: c.execute('CREATE TABLE t (v TEXT)'); c.execute(\"INSERT INTO t VALUES ('a')\")\n"
        "print(os.path.exists(sys.argv[1] + '-wal'))\n"
    )
    out = subprocess.run([sys.executable, "-c", code, str(db), str(MIA)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "True"                                     # alive while the process lived
    assert not Path(str(db) + "-wal").exists()                             # atexit closed it: WAL checkpointed away
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT v FROM t").fetchall() == [("a",)]
    finally:
        conn.close()


def test_error_rolls_back_and_releases_the_lock(tmp_path):
    repo = _repo(tmp_path)
    with pytest.raises(RuntimeError):
        with repo.connect() as c:
            c.execute("INSERT INTO t (v) VALUES ('lost')")
            raise RuntimeError("boom")
    other = sqlite3.connect(repo.database_path, timeout=0.1)
    try:
        other.execute("BEGIN IMMEDIATE")                                    # no lock left behind
        other.execute("ROLLBACK")
        assert other.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
    finally:
        other.close()


def test_cancellation_never_leaves_a_transaction_open(tmp_path):
    repo = _repo(tmp_path)

    async def writer():
        with repo.connect() as c:
            c.execute("INSERT INTO t (v) VALUES ('cancelled')")
            raise asyncio.CancelledError                                  # BaseException, not Exception

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(writer())
    with repo.connect() as c:
        assert not c.in_transaction
        assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0


def test_nested_connect_gets_its_own_transaction(tmp_path):
    repo = _repo(tmp_path)
    with pytest.raises(RuntimeError):
        with repo.connect() as outer:
            with repo.connect(busy_ms=500) as inner:
                assert inner is not outer
                inner.execute("SELECT COUNT(*) FROM t").fetchone()            # inner read is fine
            outer.execute("INSERT INTO t (v) VALUES ('outer')")
            raise RuntimeError("outer fails after the inner block ended")
    with repo.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0     # the inner exit did not commit outer work


def test_replaced_file_is_reopened(tmp_path):
    repo = _repo(tmp_path)
    with repo.connect() as c:
        c.execute("INSERT INTO t (v) VALUES ('old')")
    sqlite_pool.close_all()
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(repo.database_path) + suffix)
        if p.exists():
            p.unlink()
    with repo.connect() as c:
        c.execute("CREATE TABLE IF NOT EXISTS t (k INTEGER PRIMARY KEY, v TEXT)")
    with repo.connect() as first:
        pass
    os.replace(repo.database_path, tmp_path / "moved.sqlite3")             # file swapped underneath the pool
    with repo.connect() as c:
        assert c is not first
        c.execute("CREATE TABLE fresh (v TEXT)")
    assert repo.database_path.exists()


def test_fd_bound_per_thread(tmp_path):
    for i in range(sqlite_pool.MAX_PER_THREAD + 5):
        with Repository(tmp_path / f"db{i}.sqlite3").connect() as c:
            c.execute("SELECT 1")
    # per-thread bound: other threads (background workers from earlier tests) may hold their own connections
    assert sqlite_pool.thread_open_count() <= sqlite_pool.MAX_PER_THREAD


def test_t793_a_long_held_write_transaction_is_logged_with_its_caller(tmp_path, monkeypatch, caplog):
    """T-793 (live 15 Oct 11:19): one writer held the orchestrator database long enough that every other writer failed
    'database is locked' and /health stopped answering; nothing said who held it. A write held past HOLD_WARN_S logs
    its caller; a read never does."""
    from market_observability import sqlite_pool
    monkeypatch.setattr(sqlite_pool, "HOLD_WARN_S", 0.0)
    db = tmp_path / "t793.sqlite3"
    with caplog.at_level("WARNING", logger="market_observability.sqlite_pool"):
        with sqlite_pool.pooled_connection(db) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS t (x)")
        caplog.clear()
        with sqlite_pool.pooled_connection(db) as conn:
            conn.execute("SELECT 1").fetchone()
        assert not [r for r in caplog.records if r.getMessage() == "sqlite_write_lock_held"]
        with sqlite_pool.pooled_connection(db) as conn:
            conn.execute("INSERT INTO t VALUES (1)")
    held = [r for r in caplog.records if r.getMessage() == "sqlite_write_lock_held"]
    assert len(held) == 1
    fields = held[0].athena_fields
    assert fields["database"] == "t793.sqlite3" and any("test_t565_pooled_connection.py" in c for c in fields["caller"])
    sqlite_pool.close_thread()


def test_fd_bound_counts_only_this_thread_while_another_thread_holds_a_connection(tmp_path):
    held, release = threading.Event(), threading.Event()

    def other():
        with Repository(tmp_path / "other.sqlite3").connect() as c:
            c.execute("SELECT 1")
            held.set()
            release.wait(5)

    t = threading.Thread(target=other)
    t.start()
    try:
        assert held.wait(5)
        for i in range(sqlite_pool.MAX_PER_THREAD + 5):
            with Repository(tmp_path / f"db{i}.sqlite3").connect() as c:
                c.execute("SELECT 1")
        assert sqlite_pool.thread_open_count() == sqlite_pool.MAX_PER_THREAD
        assert sqlite_pool.open_count() > sqlite_pool.MAX_PER_THREAD   # the process-wide count was the wrong measure
    finally:
        release.set()
        t.join(5)
