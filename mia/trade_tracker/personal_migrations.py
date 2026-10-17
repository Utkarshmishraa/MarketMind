"""T-494: numbered migrations for personal carry outcomes and idea links."""
from __future__ import annotations

from pathlib import Path

from market_observability.sqlite_migrations import Migration, migrate


_MIGRATIONS = [Migration(1, "personal trades, carry outcomes and idea links", sql=(
    """CREATE TABLE IF NOT EXISTS personal_positions (
      id TEXT PRIMARY KEY, position_key TEXT NOT NULL, status TEXT NOT NULL,
      opened_at TEXT, first_seen TEXT NOT NULL, closed_at TEXT, updated_at TEXT NOT NULL, payload TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_personal_open ON personal_positions(status, position_key)",
    """CREATE TABLE IF NOT EXISTS personal_events (
      event_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, type TEXT NOT NULL, at TEXT NOT NULL,
      payload TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0)""",
    "CREATE INDEX IF NOT EXISTS idx_personal_events ON personal_events(position_id, at)",
    """CREATE TABLE IF NOT EXISTS personal_carry_outcomes (
      position_id TEXT NOT NULL, session TEXT NOT NULL, facts_json TEXT NOT NULL, updated_at TEXT NOT NULL,
      PRIMARY KEY (position_id, session))""",
    """CREATE TABLE IF NOT EXISTS personal_idea_link_events (
      event_id TEXT PRIMARY KEY, position_id TEXT NOT NULL, action TEXT NOT NULL CHECK (action IN ('LINK','UNLINK')),
      idea_id TEXT, reason TEXT, recorded_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_personal_idea_link_latest ON personal_idea_link_events(position_id, recorded_at, event_id)",
))]


def ensure_personal_schema(database_path: str | Path):
    """Create personal trade evidence tables, preserving legacy rows through a numbered migration."""
    return migrate(database_path, _MIGRATIONS)
