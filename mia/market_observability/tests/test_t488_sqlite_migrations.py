"""T-488 (ADR-16, first slice): numbered PRAGMA user_version migrations with a backup first."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from market_observability import sqlite_migrations as sm
from market_observability.sqlite_migrations import Migration, MigrationError, migrate
from market_observability.sqlite_pool import close_thread

FIXED = datetime(2026, 10, 10, 18, 30, 0, tzinfo=timezone.utc)

V1 = Migration(1, "items", sql=("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)",))
V2 = Migration(2, "items.note", sql=("ALTER TABLE items ADD COLUMN note TEXT",))
V3 = Migration(3, "tags", sql=("CREATE TABLE tags (tag TEXT PRIMARY KEY)",))


@pytest.fixture(autouse=True)
def _close_pool():
    yield
    close_thread()


def _raw(path):
    return sqlite3.connect(path)


def _version(path) -> int:
    with _raw(path) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def _tables(path) -> set[str]:
    with _raw(path) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_fresh_database_gets_every_migration_and_no_backup(tmp_path):
    db = tmp_path / "x.sqlite3"
    result = migrate(db, [V1, V2], now=lambda: FIXED)
    assert (result.from_version, result.to_version, result.applied) == (0, 2, [1, 2])
    assert result.backup_path is None                      # nothing to lose in an empty database
    assert _version(db) == 2
    assert not (tmp_path / "backups").exists()
    with _raw(db) as conn:
        assert [r[1] for r in conn.execute("PRAGMA table_info(items)")] == ["id", "name", "note"]
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"   # opened through the shared pool


def test_second_run_is_a_no_op(tmp_path):
    db = tmp_path / "x.sqlite3"
    migrate(db, [V1, V2], now=lambda: FIXED)
    again = migrate(db, [V1, V2], now=lambda: FIXED)
    assert (again.from_version, again.to_version, again.applied, again.backup_path) == (2, 2, [], None)
    assert not (tmp_path / "backups").exists()


def test_upgrade_backs_up_the_old_database_first(tmp_path):
    db = tmp_path / "x.sqlite3"
    migrate(db, [V1])
    with _raw(db) as conn:
        conn.execute("INSERT INTO items (name) VALUES ('kept')")
    result = migrate(db, [V1, V2, V3], now=lambda: FIXED)
    assert result.applied == [2, 3] and _version(db) == 3
    backup = tmp_path / "backups" / "x.sqlite3.v1.20261010T183000000000Z.bak"
    assert result.backup_path == str(backup)
    assert _version(backup) == 1 and _tables(backup) == {"items"}       # the pre-migration schema and data
    with _raw(backup) as conn:
        assert conn.execute("SELECT name FROM items").fetchall() == [("kept",)]
        assert [r[1] for r in conn.execute("PRAGMA table_info(items)")] == ["id", "name"]


def test_existing_unversioned_schema_is_backed_up_before_adoption(tmp_path):
    db = tmp_path / "legacy.sqlite3"
    with _raw(db) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        conn.execute("INSERT INTO items (name) VALUES ('legacy')")
    adopt = Migration(1, "items", sql=("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)",))
    result = migrate(db, [adopt], backup_dir=tmp_path / "bk", now=lambda: FIXED)
    assert result.applied == [1] and _version(db) == 1
    assert result.backup_path and _version(result.backup_path) == 0
    with _raw(result.backup_path) as conn:
        assert conn.execute("SELECT name FROM items").fetchall() == [("legacy",)]


def test_newer_database_is_refused_and_left_untouched(tmp_path):
    db = tmp_path / "x.sqlite3"
    migrate(db, [V1, V2, V3])
    with pytest.raises(MigrationError, match="schema version 3 but this code knows only up to 2"):
        migrate(db, [V1, V2], now=lambda: FIXED)
    assert _version(db) == 3 and _tables(db) == {"items", "tags"}
    assert not (tmp_path / "backups").exists()


def test_failed_migration_rolls_back_to_the_previous_version(tmp_path):
    db = tmp_path / "x.sqlite3"
    migrate(db, [V1])
    broken = Migration(2, "broken", sql=("CREATE TABLE half (a TEXT)", "ALTER TABLE no_such_table ADD COLUMN b TEXT"))
    with pytest.raises(MigrationError, match=r"migration 2 \(broken\) failed and was rolled back; database stays at "
                                             r"version 1"):
        migrate(db, [V1, broken], now=lambda: FIXED)
    assert _version(db) == 1
    assert _tables(db) == {"items"}                        # the first statement of migration 2 was rolled back too
    assert len(list((tmp_path / "backups").iterdir())) == 1
    fixed = migrate(db, [V1, V2], now=lambda: datetime(2026, 10, 10, 18, 31, tzinfo=timezone.utc))
    assert fixed.applied == [2] and _version(db) == 2


def test_callable_migration_runs_in_the_same_transaction(tmp_path):
    db = tmp_path / "x.sqlite3"
    seen = []

    def seed(conn):
        seen.append(conn.in_transaction)
        conn.execute("INSERT INTO items (name) VALUES ('seed')")

    migrate(db, [V1, Migration(2, "seed", apply=seed)])
    assert seen == [True]
    with _raw(db) as conn:
        assert conn.execute("SELECT name FROM items").fetchall() == [("seed",)]


def test_migration_applied_by_another_process_meanwhile_is_skipped(tmp_path, monkeypatch):
    """The version is re-read inside BEGIN IMMEDIATE: a concurrent starter that already applied migration 1 between
    our first read and our write lock must not make us apply it again (V1 has no IF NOT EXISTS, so a double apply
    would fail)."""
    db = tmp_path / "x.sqlite3"

    def other_process_wins(conn):
        other = sqlite3.connect(db)
        other.execute("BEGIN IMMEDIATE")
        other.execute(V1.sql[0])
        other.execute("PRAGMA user_version = 1")
        other.commit()
        other.close()
        return False                                     # empty when we first looked: no backup

    monkeypatch.setattr(sm, "_has_schema", other_process_wins)
    result = migrate(db, [V1, V2])
    assert result.applied == [2] and _version(db) == 2


@pytest.mark.parametrize("migrations, message", [
    ([V2], "position 1 has version 2"),
    ([V1, V1], "position 2 has version 1"),
    ([V1, V3], "position 2 has version 3"),
    ([Migration(1, "neither")], "exactly one of sql or apply"),
    ([Migration(1, "both", sql=("SELECT 1",), apply=lambda c: None)], "exactly one of sql or apply"),
])
def test_invalid_migration_lists_are_rejected_before_touching_the_database(tmp_path, migrations, message):
    db = tmp_path / "x.sqlite3"
    with pytest.raises(MigrationError, match=message):
        migrate(db, migrations)
    assert not db.exists()


def test_a_migration_that_keeps_failing_writes_one_copy_not_one_per_call(tmp_path):
    """19 Oct live: news.db's migration script was hidden by the Docker data mount, so migration 1 failed on every call
    and each call wrote a 160 MB pre-migration copy (596 copies, 85 GB). A copy of the same version within 24 h is
    reused."""
    db = tmp_path / "x.sqlite3"
    migrate(db, [V1])
    broken = Migration(2, "broken", sql=("ALTER TABLE no_such_table ADD COLUMN b TEXT",))
    for minute in range(5):
        with pytest.raises(MigrationError):
            migrate(db, [V1, broken], now=lambda m=minute: datetime(2026, 10, 19, 3, m, tzinfo=timezone.utc))
    assert len(list((tmp_path / "backups").iterdir())) == 1
