"""T-565: one long-lived SQLite connection per database per thread (shared by Repository.connect helpers).

Why: every helper call used to open and close its own connection. When the last connection to a WAL database
closes, SQLite checkpoints the WAL into the main file and deletes it (https://sqlite.org/wal.html), so each short
call paid WAL creation + checkpoint + delete, and each commit paid a full fsync under synchronous=FULL.

What this does:
- Each thread keeps one open connection per database file (thread-local; a connection is only ever used by the
  thread that opened it). The WAL then lives as long as the process, and per-call setup cost goes away.
- PRAGMA journal_mode=WAL, synchronous=NORMAL (user decision 9 Oct 2026; in WAL mode NORMAL cannot corrupt the
  database on power loss, the last committed transactions may roll back: https://sqlite.org/pragma.html#pragma_synchronous),
  journal_size_limit and the caller's foreign_keys choice are set ONCE when the connection opens.
- busy_timeout is applied on every checkout (callers pass different values: READ_BUSY_MS vs the 30 s writer default).
- Every checkout ends its transaction: commit on success, rollback on any exception (BaseException included, so a
  cancelled task never leaves a lock held on a pooled connection).
- A nested checkout of the same database in the same thread gets a fresh short-lived connection (the old
  behaviour), so an inner block can never commit or roll back the outer block's transaction.
- A file that was deleted or replaced (different inode) is reopened; a connection that errored is discarded.
- Each thread keeps at most MAX_PER_THREAD databases open (LRU), so test runs with many temp DBs do not leak fds.
- close_all() closes every pooled connection; it runs at interpreter exit (atexit) and is safe to call any time.
"""
from __future__ import annotations

import atexit
import logging
import os
import sqlite3
import threading
import time
import traceback
import weakref
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MAX_PER_THREAD = 8
# T-793: a write transaction held this long blocks every other writer (busy_timeout 30 s, then 'database is locked');
# log who held it so a hang names its holder.
HOLD_WARN_S = float(os.getenv("SQLITE_HOLD_WARN_SECONDS", "5"))
_log = logging.getLogger(__name__)
JOURNAL_SIZE_LIMIT = 64 * 1024 * 1024   # truncate the WAL back to <= 64 MiB after a checkpoint (it is not deleted now)
# T-2943: prepared statements a pooled connection keeps. Python's default of 128 cost 3.4 MB per connection (synthetic,
# real ideas schema, reads with IN lists of 1-200 ids, each length a statement of its own), one connection per thread per
# database and never given back while the thread lives. Preparing a statement again is a fraction of a millisecond.
# Technical bound, no trading value.
CACHED_STATEMENTS = 32


class _Entry:
    __slots__ = ("conn", "ident", "pid", "busy_ms", "foreign_keys", "depth")

    def __init__(self, conn: sqlite3.Connection, ident: tuple[int, int] | None, busy_ms: int, foreign_keys: bool) -> None:
        self.conn, self.ident, self.pid, self.busy_ms = conn, ident, os.getpid(), busy_ms
        self.foreign_keys, self.depth = foreign_keys, 0


class _Holder:
    """Per-thread pool, held only by the thread-local (the registry is weak): when a thread ends, its holder and its
    connections are freed (sqlite3 closes a connection on deallocation)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.entries: "OrderedDict[str, _Entry]" = OrderedDict()


_local = threading.local()
_registry: "weakref.WeakSet[_Holder]" = weakref.WeakSet()
_registry_lock = threading.Lock()


def _holder() -> _Holder:
    holder = getattr(_local, "holder", None)
    if holder is None:
        holder = _local.holder = _Holder()
        with _registry_lock:
            _registry.add(holder)
    return holder


def _ident(path: str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def _close(conn: sqlite3.Connection) -> None:
    try:
        conn.close()
    except Exception:
        pass


def _open(path: str, busy_ms: int, foreign_keys: bool) -> sqlite3.Connection:
    # check_same_thread=False only so close_all() (atexit) can close it from the main thread; the pool itself never
    # hands a connection to any thread other than the one that opened it.
    conn = sqlite3.connect(path, timeout=min(10, busy_ms / 1000), check_same_thread=False,
                           cached_statements=CACHED_STATEMENTS)
    try:
        conn.execute(f"PRAGMA busy_timeout = {int(busy_ms)}")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
        conn.execute(f"PRAGMA journal_size_limit = {JOURNAL_SIZE_LIMIT}")
    except Exception:
        _close(conn)
        raise
    return conn


# The connection helpers every store wraps this pool in (SideStore.connect, Repository.connect, announced_connection):
# they are never the code that held the block. 19 Nov 2026: every slow line read "side_stores.py:97:connect", which named
# the helper and hid the read behind it, so two days of "Database ... was slow" could not be traced to its caller.
WRAPPER_FUNCTIONS = frozenset({"connect", "announced_connection", "read_connection", "initialize"})


def _callers() -> list[str]:
    """The code that opened the block (file:line function), innermost last; the pool's own frames and the stores'
    connection helpers (WRAPPER_FUNCTIONS) left out."""
    return [f"{f.filename.replace(chr(92), '/').rsplit('/', 2)[-1]}:{f.lineno} {f.name}"
            for f in traceback.extract_stack(limit=14)[:-3]
            if "contextlib" not in f.filename and not f.filename.endswith("sqlite_pool.py")
            and f.name not in WRAPPER_FUNCTIONS]


# T-4077 (17 Nov 13:00:47-13:01:05: in the ideas service a feed read took 8.5 s and a 15 ms read 10.6 s at once, the 2 s
# loop watchdog logged nothing and sqlite_write_lock_held, which needs a write held 5 s, said nothing either): a block on
# a pooled connection lasting SLOW_WARN_S or more logs ONE line naming the database, the read or write that held it (its
# caller), the seconds it spent working (this thread's CPU) and waiting (a lock, a WAL checkpoint, the disk, or another
# busy thread holding the GIL), whether a write was open, and the -wal file size, so the next stall names its cause.
# No SQL text or values are logged. Technical bound, no trading value (SQLITE_SLOW_WARN_SECONDS).
SLOW_WARN_S = float(os.getenv("SQLITE_SLOW_WARN_SECONDS", "2"))


def _note_slow(conn: sqlite3.Connection, path: str, started: float, cpu: float) -> None:
    took = time.monotonic() - started
    if took < SLOW_WARN_S:
        return
    working = max(0.0, time.thread_time() - cpu)
    try:
        wal_mb = os.stat(f"{path}-wal").st_size / 1048576
    except OSError:
        wal_mb = 0.0
    caller = (_callers() or ["?"])[-1].replace(" ", ":")
    _log.warning("sqlite_slow database=%s caller=%s seconds=%.1f working_s=%.1f waiting_s=%.1f in_write=%s wal_mb=%.1f "
                 "thread=%s threads=%d", os.path.basename(path), caller, took, working, max(0.0, took - working),
                 "yes" if conn.in_transaction else "no", wal_mb, threading.current_thread().name,
                 threading.active_count())


def _note_long_hold(conn: sqlite3.Connection, path: str, started: float) -> None:
    held = time.monotonic() - started
    if held < HOLD_WARN_S or not conn.in_transaction:
        return
    frames = _callers()
    _log.warning("sqlite_write_lock_held", extra={"log_event": "sqlite_write_lock_held", "log_fields": {
        "database": os.path.basename(path), "held_seconds": round(held, 1), "thread": threading.current_thread().name,
        "caller": frames[-6:]}})


def _finish(conn: sqlite3.Connection, ok: bool) -> None:
    if ok:
        conn.commit()
    elif conn.in_transaction:
        conn.rollback()


@contextmanager
def pooled_connection(database_path: "str | Path", busy_ms: int = 30000,
                      foreign_keys: bool = True) -> Iterator[sqlite3.Connection]:
    """Yield this thread's connection to `database_path` (sqlite3.Row rows); commit on success, roll back on error."""
    path = os.path.abspath(os.fspath(database_path))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    holder = _holder()
    with holder.lock:
        entry = holder.entries.get(path)
        if entry is not None and (entry.pid != os.getpid() or entry.ident != _ident(path)):
            holder.entries.pop(path, None)      # forked child, or the file was deleted / replaced underneath us
            if entry.pid == os.getpid():
                _close(entry.conn)
            entry = None
        nested = entry is not None and entry.depth > 0
    if nested:
        # inner block on the same thread: a separate short-lived connection, exactly as before T-565
        conn = _open(path, busy_ms, foreign_keys)
        conn.row_factory = sqlite3.Row
        started, cpu = time.monotonic(), time.thread_time()
        try:
            ok = False
            yield conn
            ok = True
        finally:
            try:
                _note_slow(conn, path, started, cpu)
                _note_long_hold(conn, path, started)
                _finish(conn, ok)
            finally:
                _close(conn)
        return

    if entry is None:
        conn = _open(path, busy_ms, foreign_keys)
        entry = _Entry(conn, _ident(path), busy_ms, foreign_keys)
        with holder.lock:
            holder.entries[path] = entry
            while len(holder.entries) > MAX_PER_THREAD:
                _, old = holder.entries.popitem(last=False)
                if old.depth == 0:
                    _close(old.conn)
    with holder.lock:
        holder.entries.move_to_end(path)
    conn = entry.conn
    discard = False
    try:
        if entry.busy_ms != busy_ms:
            conn.execute(f"PRAGMA busy_timeout = {int(busy_ms)}")
            entry.busy_ms = busy_ms
        if entry.foreign_keys != foreign_keys:   # no transaction is open here, so the pragma takes effect
            conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
            entry.foreign_keys = foreign_keys
        conn.row_factory = sqlite3.Row
    except sqlite3.ProgrammingError:
        # closed underneath us (close_all from another thread, or a caller called close()): reopen once
        with holder.lock:
            holder.entries.pop(path, None)
        with pooled_connection(path, busy_ms, foreign_keys) as fresh:
            yield fresh
        return
    entry.depth += 1
    ok = False
    started, cpu = time.monotonic(), time.thread_time()
    try:
        yield conn
        ok = True
    except BaseException:
        discard = True
        raise
    finally:
        entry.depth -= 1
        try:
            _note_slow(conn, path, started, cpu)
            _note_long_hold(conn, path, started)
            _finish(conn, ok)
        except BaseException:
            discard = True
            if ok:
                raise
        finally:
            if discard:
                with holder.lock:
                    if holder.entries.get(path) is entry:
                        holder.entries.pop(path, None)
                _close(conn)


def hold_open(database_path: "str | Path") -> sqlite3.Connection:
    """T-1640: an idle connection the caller keeps for the life of its process, so the WAL database keeps its -wal and
    -shm files when every other connection closes (SQLite deletes them when the LAST connection closes,
    https://sqlite.org/wal.html). A reader on a read-only mount cannot create those files and fails "unable to open
    database file" without them (verified 24 Oct 2026, SQLite 3.46.1 in the service image). Same pragmas as the pool;
    it holds no transaction, so checkpoints are never blocked. The file must exist (this never creates a database)."""
    path = os.path.abspath(os.fspath(database_path))
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    conn = _open(path, 30000, False)
    conn.execute("SELECT count(*) FROM sqlite_master").fetchone()   # opens the WAL (creates -wal / -shm if missing)
    return conn


def close_thread() -> None:
    """Close the calling thread's pooled connections."""
    holder = getattr(_local, "holder", None)
    if holder is None:
        return
    with holder.lock:
        entries = list(holder.entries.values())
        holder.entries.clear()
    for entry in entries:
        _close(entry.conn)


def close_all() -> int:
    """Close every pooled connection in every thread (shutdown). Returns how many were closed."""
    with _registry_lock:
        holders = list(_registry)
    closed = 0
    for holder in holders:
        with holder.lock:
            entries = list(holder.entries.values())
            holder.entries.clear()
        for entry in entries:
            if entry.pid == os.getpid():
                _close(entry.conn)
                closed += 1
    return closed


def open_count() -> int:
    """Pooled connections currently open in this process (all threads)."""
    with _registry_lock:
        holders = list(_registry)
    return sum(len(h.entries) for h in holders if any(e.pid == os.getpid() for e in h.entries.values()))



def thread_open_count() -> int:
    """Pooled connections the calling thread holds open (the MAX_PER_THREAD bound applies to this number)."""
    holder = _holder()
    with holder.lock:
        return sum(1 for e in holder.entries.values() if e.pid == os.getpid())

atexit.register(close_all)
