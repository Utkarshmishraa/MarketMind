"""T-494: personal carry facts and the user's idea link are stored by numbered migration."""
from __future__ import annotations

import sqlite3

from shared.observability.sqlite_migrations import user_version
from trades.personal_migrations import ensure_personal_schema


def test_t494_tracker_migration_creates_schema_on_empty_database(tmp_path):
    path = tmp_path / "tracker.sqlite3"

    result = ensure_personal_schema(path)

    assert result.applied == [1, 2, 3, 4, 5, 6, 7, 8, 9]   # one chain: broker orders (T-977), personal (T-494), advice (T-1185), indexes (T-2125, T-2130), kept day nets (T-2113), idea matches (T-2512), day best points (T-993), idea entry on the match (T-2928)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 9
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"personal_positions", "personal_events", "personal_carry_outcomes", "personal_idea_link_events", "personal_idea_match"} <= tables


def test_t494_tracker_migration_preserves_copy_shaped_legacy_rows(tmp_path):
    path = tmp_path / "copy-shaped-tracker.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE personal_positions (
              id TEXT PRIMARY KEY, position_key TEXT NOT NULL, status TEXT NOT NULL,
              opened_at TEXT, first_seen TEXT NOT NULL, closed_at TEXT, updated_at TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE personal_events (
              event_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, type TEXT NOT NULL,
              at TEXT NOT NULL, payload TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0);
            INSERT INTO personal_positions VALUES ('position-1', 'NFO|X|NRML', 'CLOSED', NULL,
              '2026-10-17T04:00:00+00:00', '2026-10-17T04:01:00+00:00', '2026-10-17T04:01:00+00:00', '{"status":"CLOSED"}');
            INSERT INTO personal_events VALUES ('event-1', 'position-1', 'PERSONAL_CLOSED',
              '2026-10-17T04:01:00+00:00', '{"event_id":"event-1"}', 1);
        """)

    result = ensure_personal_schema(path)

    assert result.applied == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    assert result.backup_path
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT id, payload FROM personal_positions").fetchone() == (
            "position-1", '{"status":"CLOSED"}')
        assert conn.execute("SELECT event_id, delivered FROM personal_events").fetchone() == ("event-1", 1)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 9


def test_t494_personal_tables_exist_after_the_trade_repository_migrated_first(tmp_path):
    """Regression (650a87d9 gate): TradeRepository.initialize() took the file to user_version 1 (T-977 broker orders)
    and a separate personal chain, also numbered 1, then saw "up to date" and never made personal_positions."""
    from trades.personal_trades import PersonalConfig, PersonalTracker
    from trades.storage import TradeRepository

    path = tmp_path / "tracker.sqlite3"
    repo = TradeRepository(path)
    repo.initialize()                                   # the Tracker service order: repository first
    PersonalTracker(repo, PersonalConfig()).initialize()
    with sqlite3.connect(path) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert user_version(conn) == 9
    assert {"broker_orders", "broker_order_events", "personal_positions", "personal_events",
            "personal_carry_outcomes", "personal_idea_link_events", "personal_day_net", "personal_idea_match", "personal_day_best"} <= tables
