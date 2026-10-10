"""Durable notification inbox. Ambiguous sends require review, not blind retry."""
import json
import sqlite3
import time
from pathlib import Path
from contextlib import contextmanager

from market_observability.sqlite_migrations import Migration, migrate

# T-488 (ADR-16): numbered schema migrations tracked in PRAGMA user_version, backup first (see sqlite_migrations).
# Version 1 is the original table; IF NOT EXISTS lets an existing version-0 database adopt it without a change.
MIGRATIONS = (
    Migration(1, "notifications table", sql=(
        "CREATE TABLE IF NOT EXISTS notifications (event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
        "state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0)",)),
)


class NotificationRepository:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def initialize(self):
        """Run the numbered migrations (backup first; refuses a database newer than this code)."""
        return migrate(self.path, MIGRATIONS)

    def accept(self, event_id, payload):
        encoded = json.dumps(payload, sort_keys=True, allow_nan=False)
        with self.connect() as conn:
            existing = conn.execute("SELECT payload FROM notifications WHERE event_id=?", (event_id,)).fetchone()
            if existing and existing["payload"] != encoded:
                raise ValueError("Event ID already belongs to different content")
            conn.execute("INSERT OR IGNORE INTO notifications(event_id,payload,state) VALUES (?,?,'PENDING')", (event_id, encoded))
        return self.get(event_id)

    def get(self, event_id):
        with self.connect() as conn:
            row = conn.execute("SELECT event_id,state,attempts FROM notifications WHERE event_id=?", (event_id,)).fetchone()
        return dict(row) if row else None

    def claim(self):
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM notifications WHERE state IN ('PENDING','FAILED_RETRYABLE') AND due<=? ORDER BY rowid LIMIT 1", (time.time(),)).fetchone()
            if not row:
                return None
            conn.execute("UPDATE notifications SET state='SENDING',attempts=attempts+1 WHERE event_id=?", (row["event_id"],))
        return {**dict(row), "payload": json.loads(row["payload"])}

    def finish(self, event_id, state, delay=0):
        with self.connect() as conn:
            conn.execute("UPDATE notifications SET state=?,due=? WHERE event_id=?", (state, time.time()+delay, event_id))
