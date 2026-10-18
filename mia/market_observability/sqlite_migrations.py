"""T-488 (ADR-16, first slice): numbered SQLite schema migrations tracked in ``PRAGMA user_version``.

Rules (ADR-16, docs/reviews/2026-10/01-architecture.md):
- A database's schema version is ``PRAGMA user_version`` (https://sqlite.org/pragma.html#pragma_user_version).
  Migration N moves the schema from version N-1 to N. Versions are 1..N with no gaps or duplicates.
- Before the first pending migration runs, the database is copied with ``VACUUM INTO`` into a backup file
  (https://sqlite.org/lang_vacuum.html#vacuuminto: a transactionally consistent copy, safe while other connections
  read or write). A brand-new database (no schema objects yet) has nothing to lose and is not backed up.
- Each migration runs in its own ``BEGIN IMMEDIATE`` transaction together with its ``user_version`` bump, so a failed
  migration leaves the database exactly at the previous version (SQLite DDL is transactional). The version is re-read
  inside the write lock, so two processes starting together never apply the same migration twice.
- Running again at the target version does nothing (idempotent). A database NEWER than the code (user_version above
  the highest known migration) is refused: old code must never write to a schema it does not understand.
- Connections come from the shared pool (``market_observability.sqlite_pool``: WAL, synchronous=NORMAL,
  busy_timeout), never a private connector.

A migration is either a tuple of single SQL statements or a callable ``apply(conn)``. Never use
``executescript()`` inside a migration: it COMMITs first and would break the one-transaction-per-migration rule.
"""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from market_observability.sqlite_pool import pooled_connection


class MigrationError(RuntimeError):
    """A migration list is invalid, the database is newer than the code, or a migration failed."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: tuple[str, ...] = ()
    apply: Callable[[sqlite3.Connection], None] | None = None


@dataclass
class MigrationResult:
    path: str
    from_version: int
    to_version: int
    applied: list[int] = field(default_factory=list)
    backup_path: str | None = None


def validate(migrations: Sequence[Migration]) -> int:
    """Check the list is versions 1..N in order with exactly one of ``sql`` / ``apply``; return N."""
    for expected, migration in enumerate(migrations, start=1):
        if not isinstance(migration.version, int) or migration.version != expected:
            raise MigrationError(f"migration versions must be 1..N in order; position {expected} has "
                                 f"version {migration.version!r}")
        if bool(migration.sql) == (migration.apply is not None):
            raise MigrationError(f"migration {migration.version} ({migration.name}): give exactly one of sql or apply")
    return len(migrations)


def user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _has_schema(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is not None


BACKUP_REUSE_HOURS = 24


def _recent_backup(backup_dir: Path, db_path: str, version: int, now: datetime) -> str | None:
    """19 Oct (85 GB of news.db copies): a migration that keeps failing must not write a fresh copy on every call. A
    copy of the same database at the same version made within BACKUP_REUSE_HOURS is reused (it holds the same data:
    a failed migration rolled back)."""
    if not backup_dir.is_dir():
        return None
    cutoff = now.timestamp() - BACKUP_REUSE_HOURS * 3600
    found = [p for p in backup_dir.glob(f"{Path(db_path).name}.v{version}.*.bak") if p.is_file() and p.stat().st_mtime >= cutoff]
    return str(max(found, key=lambda p: p.stat().st_mtime)) if found else None


def _backup(conn: sqlite3.Connection, db_path: str, backup_dir: Path, version: int, now: datetime) -> str:
    recent = _recent_backup(backup_dir, db_path, version, now)
    if recent:
        return recent
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = backup_dir / f"{Path(db_path).name}.v{version}.{stamp}.bak"
    if target.exists():
        raise MigrationError(f"backup target already exists: {target}")
    conn.execute("VACUUM INTO ?", (str(target),))
    if not target.is_file() or target.stat().st_size == 0:
        raise MigrationError(f"pre-migration backup was not written: {target}")
    return str(target)


def migrate(database_path: "str | Path", migrations: Sequence[Migration], *, backup_dir: "str | Path | None" = None,
            now: Callable[[], datetime] | None = None, foreign_keys: bool = True) -> MigrationResult:
    """Bring ``database_path`` up to ``len(migrations)``; back up first; refuse a newer database. See module doc."""
    target = validate(migrations)
    path = os.path.abspath(os.fspath(database_path))
    folder = Path(backup_dir) if backup_dir is not None else Path(path).parent / "backups"
    clock = now or (lambda: datetime.now(timezone.utc))
    with pooled_connection(path, foreign_keys=foreign_keys) as conn:
        if conn.in_transaction:
            conn.commit()
        current = user_version(conn)
        result = MigrationResult(path=path, from_version=current, to_version=current)
        if current > target:
            raise MigrationError(f"{path} is at schema version {current} but this code knows only up to {target}; "
                                 f"refusing to downgrade or write to a newer schema")
        if current == target:
            return result
        if current > 0 or _has_schema(conn):
            result.backup_path = _backup(conn, path, folder, current, clock())
        for migration in migrations[current:]:
            conn.execute("BEGIN IMMEDIATE")
            try:
                now_version = user_version(conn)
                if now_version >= migration.version:      # another process applied it while we waited for the lock
                    conn.rollback()
                    continue
                if now_version != migration.version - 1:
                    raise MigrationError(f"{path}: expected schema version {migration.version - 1} before migration "
                                         f"{migration.version}, found {now_version}")
                if migration.apply is not None:
                    migration.apply(conn)
                else:
                    for statement in migration.sql:
                        conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {int(migration.version)}")
                conn.commit()
            except Exception as exc:
                if conn.in_transaction:
                    conn.rollback()
                if isinstance(exc, MigrationError):
                    raise
                raise MigrationError(f"{path}: migration {migration.version} ({migration.name}) failed and was rolled "
                                     f"back; database stays at version {user_version(conn)}; backup: "
                                     f"{result.backup_path}: {type(exc).__name__}: {exc}") from exc
            result.applied.append(migration.version)
        result.to_version = user_version(conn)
    return result
