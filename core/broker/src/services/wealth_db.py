"""
Shared DB helper used by all wealth-enhancement services.

Reads DB_PATH from the environment (same default as knowledge_repository.py) and runs the 001_add_wealth_features.sql
migration once on first import.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from pathlib import Path

from shared.observability.sqlite_migrations import Migration, migrate
from shared.data_dirs import BROKER_DATA_DIR
from src.services.platform_service import get_db_path as _platform_db_path

_SERVER_ROOT = Path(__file__).resolve().parents[2]    # core/broker/
# 19 Oct (85 GB of news.db copies): the scripts lived under data/, which Docker mounts the state volume over, so the
# image's scripts were hidden, migration 1 failed with FileNotFoundError on every call and each call left a 160 MB
# pre-migration copy. They ship with the code now, outside every data mount.
_MIGRATION_SQL = _SERVER_ROOT / "migrations" / "001_add_wealth_features.sql"
_MANUAL_HOLDINGS_SQL = _SERVER_ROOT / "migrations" / "002_manual_holdings.sql"

# Global write lock — shared by all services that write to the same SQLite DB.
# Prevents "database is locked" when multiple threads write simultaneously.
DB_WRITE_LOCK = threading.Lock()


def resolve_db_path(configured: str | None = None) -> str:
    """Return the absolute path to the SQLite database as a string.

    Resolution order:
      1. ``configured`` argument (if provided).
      2. ``DB_PATH`` environment variable.
      3. Default from platform_service (``<project>/data/news.db``).

    On Linux/WSL: a Windows-style path (``C:\\...``) in the env var is
    automatically converted to its ``/mnt/<drive>/...`` mount point so that
    data previously stored via WSL remains accessible without manual edits.
    On Windows (``os.name == 'nt'``) the path is used as-is.
    """
    raw = str(configured or os.environ.get("DB_PATH") or "").strip()
    if not raw:
        return _platform_db_path().as_posix()

    windows_absolute = re.match(r"^[A-Za-z]:[\\/]", raw)

    # Keep a native Windows absolute path as a string. This also avoids
    # asking pathlib to construct a WindowsPath when a platform is simulated
    # in a POSIX test process.
    if os.name == "nt" and windows_absolute:
        return raw

    # On Linux/WSL: convert a Windows-style absolute path to its mount point.
    if os.name != "nt" and windows_absolute:
        drive = raw[0].lower()
        remainder = raw[2:].replace("\\", "/").lstrip("/")
        return f"/mnt/{drive}/{remainder}"

    path = Path(raw)
    if not path.is_absolute():
        path = (BROKER_DATA_DIR.parent / path).resolve()   # T-2508: relative to core/server (the data's folder)
    return path.as_posix()


def db_path() -> str:
    return resolve_db_path()


def apply_preferred_sqlite_pragmas(conn: sqlite3.Connection) -> None:
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
        except sqlite3.OperationalError:
            pass
    try:
        # Let SQLite retry internally for up to 30s instead of raising
        # "database is locked" immediately — WAL already lets readers proceed
        # concurrently with a writer, this just covers writer-vs-writer waits.
        conn.execute("PRAGMA busy_timeout=30000")
    except sqlite3.OperationalError:
        pass


def connect_db(path: str | None = None, timeout: float = 30, read_only: bool = False) -> sqlite3.Connection:
    """
    Single entry point for opening the shared news.db connection with the
    pragmas that make concurrent reads/writes safe (WAL + busy_timeout).
    Use this instead of a bare sqlite3.connect(db_path()) anywhere in the
    codebase — a connection opened without these pragmas can hold (or get
    stuck behind) a rollback-journal write lock and block unrelated reads
    such as /settings for the full request timeout.

    ``read_only`` (T-1257) opens the file with SQLite's ``mode=ro``: no statement can write, the file is never
    created, and closing the connection never checkpoints the WAL into the store (a plain connection's last close
    does), so the store's bytes stay exactly as they were.
    """
    target = path or db_path()
    if read_only:
        conn = sqlite3.connect(Path(target).resolve().as_uri() + "?mode=ro", timeout=timeout, uri=True)
        conn.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
        return conn
    conn = sqlite3.connect(target, timeout=timeout)
    apply_preferred_sqlite_pragmas(conn)
    return conn


def ensure_wealth_schema() -> None:
    path = db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    migrate(path, _WEALTH_MIGRATIONS)


def _apply_sql_file(conn: sqlite3.Connection, path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(path)
    for statement in path.read_text(encoding="utf-8").split(";"):
        statement = statement.strip()
        if statement:
            conn.execute(statement)


def _apply_wealth_features(conn: sqlite3.Connection) -> None:
    _apply_sql_file(conn, _MIGRATION_SQL)
    _rename_strategy_key(conn)


def _apply_manual_holdings(conn: sqlite3.Connection) -> None:
    _apply_sql_file(conn, _MANUAL_HOLDINGS_SQL)


def _rename_strategy_key(conn: sqlite3.Connection) -> None:
    """Databases created before 4 Oct keyed strategy_performance on ``signal_type``
    while every reader and writer uses ``strategy_name`` (so nothing was ever stored).
    Rename the key column in place; a no-op once renamed or on new databases."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(strategy_performance)")}
    if "signal_type" in columns and "strategy_name" not in columns:
        conn.execute("ALTER TABLE strategy_performance RENAME COLUMN signal_type TO strategy_name")


_WEALTH_MIGRATIONS = (
    Migration(1, "wealth features", apply=_apply_wealth_features),
    Migration(2, "manual holdings", apply=_apply_manual_holdings),
    # T-2590 (owner 1 Nov 2026): the manual-holdings import is deleted (Kite holdings show by themselves). The live store
    # held 0 rows when it was retired, and the migration runner copies the database before this runs.
    Migration(3, "drop manual holdings", sql=(
        "DROP TABLE IF EXISTS manual_holdings",
        "DROP TABLE IF EXISTS manual_holdings_meta",
    )),
    # T-3614 (15 Nov 2026): the signal feedback store is deleted with its routes: it keyed on the ticker alerts the
    # retired scanner wrote (T-3610) and no page sent or read feedback.
    Migration(4, "drop signal feedback", sql=("DROP TABLE IF EXISTS signal_feedback",)),
)
