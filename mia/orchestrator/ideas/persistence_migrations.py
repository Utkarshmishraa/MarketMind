"""T-494: numbered migrations for durable journal and alert evidence."""
from __future__ import annotations

from pathlib import Path

from market_observability.sqlite_migrations import Migration, migrate


_MIGRATIONS = [Migration(1, "journal and alert history", sql=(
    """CREATE TABLE IF NOT EXISTS idea_alert_snapshots (
      event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT, event_type TEXT,
      received_at TEXT, first_shown_at TEXT NOT NULL, idea_price REAL, bid REAL, ask REAL, ltp REAL, spread_pct REAL,
      quote_as_of TEXT, quote_source TEXT, quote_verdict TEXT, quote_missing_reason TEXT)""",
    "CREATE INDEX IF NOT EXISTS idea_alert_snapshots_idea ON idea_alert_snapshots(idea_id)",
    """CREATE TABLE IF NOT EXISTS idea_marks (
      idea_id TEXT NOT NULL, kind TEXT NOT NULL, mode TEXT NOT NULL, session TEXT NOT NULL, at TEXT NOT NULL,
      price REAL NOT NULL, bar_minutes INTEGER NOT NULL, recorded_at TEXT NOT NULL, PRIMARY KEY (idea_id, kind))""",
    """CREATE TABLE IF NOT EXISTS idea_process_journal (
      entry_id INTEGER PRIMARY KEY AUTOINCREMENT, idea_id TEXT NOT NULL, mode TEXT NOT NULL, recorded_at TEXT NOT NULL,
      followed_plan INTEGER, rule_broken TEXT, failure_code TEXT, note TEXT, mood TEXT)""",
    "CREATE INDEX IF NOT EXISTS idea_process_journal_idea ON idea_process_journal(idea_id, entry_id)",
    """CREATE TABLE IF NOT EXISTS alert_acks (
      id INTEGER PRIMARY KEY AUTOINCREMENT, alert_key TEXT NOT NULL, symbol TEXT NOT NULL DEFAULT '',
      kind TEXT NOT NULL DEFAULT '', action TEXT NOT NULL CHECK (action IN ('ACK','SNOOZE')), acked_at TEXT NOT NULL,
      snooze_until TEXT, by TEXT NOT NULL DEFAULT 'operator', source TEXT NOT NULL DEFAULT 'dashboard')""",
    "CREATE INDEX IF NOT EXISTS idx_alert_acks_key ON alert_acks(alert_key, id)",
    """CREATE TABLE IF NOT EXISTS alert_history (
      id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE, session TEXT NOT NULL, event_at TEXT,
      recorded_at TEXT NOT NULL, tier TEXT NOT NULL DEFAULT 'info', event_type TEXT NOT NULL DEFAULT '',
      category TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', symbol TEXT NOT NULL DEFAULT '',
      tradingsymbol TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', position_id TEXT NOT NULL DEFAULT '',
      idea_id TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '')""",
    "CREATE INDEX IF NOT EXISTS idx_alert_history_session ON alert_history(session, event_at)",
    """CREATE TABLE IF NOT EXISTS alert_history_marks (
      id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL,
      state TEXT NOT NULL CHECK (state IN ('SHOWN','COLLAPSED','CAPPED','ACKED','SNOOZED')),
      marked_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'dashboard', UNIQUE (event_id, state))""",
    """CREATE TABLE IF NOT EXISTS ui_prefs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, pref TEXT NOT NULL, value TEXT NOT NULL, set_at TEXT NOT NULL,
      source TEXT NOT NULL DEFAULT 'dashboard')""",
    "CREATE INDEX IF NOT EXISTS idx_ui_prefs_pref ON ui_prefs(pref, id)",
))]


def ensure_persistence_schema(database_path: str | Path):
    """Create T-494 evidence tables with a backup and transactional user_version migration."""
    return migrate(database_path, _MIGRATIONS)
