"""T-488 (ADR-16): the notification inbox is the first database on numbered user_version migrations."""
from __future__ import annotations

import sqlite3

import pytest

from market_observability.sqlite_migrations import MigrationError
from market_observability.sqlite_pool import close_thread
from telegram_bot.storage import NotificationRepository

LEGACY_SCHEMA = ("CREATE TABLE IF NOT EXISTS notifications (event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                 "state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0)")


@pytest.fixture(autouse=True)
def _close_pool():
    yield
    close_thread()


def _version(path) -> int:
    with sqlite3.connect(path) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def test_fresh_inbox_is_at_schema_version_1(tmp_path):
    repo = NotificationRepository(tmp_path / "notifications.sqlite3")
    repo.initialize()
    assert _version(repo.path) == 1
    assert repo.accept("e1", {"a": 1})["state"] == "PENDING"
    assert not (tmp_path / "backups").exists()


def test_live_shaped_inbox_is_backed_up_then_versioned_with_rows_kept(tmp_path):
    path = tmp_path / "notifications.sqlite3"
    with sqlite3.connect(path) as conn:                  # what the pre-T-488 code left on disk: version 0
        conn.execute(LEGACY_SCHEMA)
        conn.execute("INSERT INTO notifications (event_id, payload, state) VALUES ('old', '{}', 'DELIVERED')")
    repo = NotificationRepository(path)
    repo.initialize()
    assert _version(path) == 1
    assert repo.get("old") == {"event_id": "old", "state": "DELIVERED", "attempts": 0}
    backups = list((tmp_path / "backups").iterdir())
    assert len(backups) == 1 and backups[0].name.startswith("notifications.sqlite3.v0.")
    with sqlite3.connect(backups[0]) as conn:
        assert conn.execute("SELECT event_id FROM notifications").fetchall() == [("old",)]
    repo.initialize()                                    # restart: no second backup, nothing re-applied
    assert len(list((tmp_path / "backups").iterdir())) == 1


def test_inbox_written_by_newer_code_is_refused(tmp_path):
    path = tmp_path / "notifications.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute(LEGACY_SCHEMA)
        conn.execute("PRAGMA user_version = 2")
    with pytest.raises(MigrationError, match="refusing to downgrade"):
        NotificationRepository(path).initialize()
    assert _version(path) == 2
