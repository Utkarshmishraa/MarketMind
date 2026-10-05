"""Forwarding safety (architecture D5 / P0-7, T-250 WS-A).

When NOTIFICATION_FORWARDING_ENABLED is switched on, only approvals made AFTER the switch-on moment and within
NOTIFICATION_FORWARD_MAX_AGE_SECONDS (default 900) may be forwarded. Everything older is marked
`NOT_FORWARDED_STALE`, never sent. The switch-on time is persisted so a restart does not move it, and switching
off clears it (re-enabling later starts a new window). Forwarding itself stays OFF by default.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

STALE_STATUS = "NOT_FORWARDED_STALE"


def max_age_seconds() -> float:
    try:
        value = float(os.getenv("NOTIFICATION_FORWARD_MAX_AGE_SECONDS", "") or 900)
    except ValueError:
        return 900.0
    return value if value > 0 else 900.0


class ForwardGuard:
    def __init__(self, connect):
        """`connect` is the Orchestrator Repository.connect context manager (WAL + busy_timeout)."""
        self.connect = connect

    def _ensure(self, conn) -> None:
        conn.execute("CREATE TABLE IF NOT EXISTS forwarding_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def switch_on_time(self, enabled: bool, now: datetime | None = None) -> str | None:
        """Persisted ISO time forwarding was first seen ON (None while OFF)."""
        now = now or datetime.now(timezone.utc)
        with self.connect() as conn:
            self._ensure(conn)
            row = conn.execute("SELECT value FROM forwarding_state WHERE key='enabled_since'").fetchone()
            if not enabled:
                if row:
                    conn.execute("DELETE FROM forwarding_state WHERE key='enabled_since'")
                return None
            if row:
                return row["value"]
            conn.execute("INSERT INTO forwarding_state VALUES ('enabled_since', ?)", (now.isoformat(),))
            return now.isoformat()

    def cutoff(self, enabled: bool, now: datetime | None = None) -> str | None:
        """Approvals decided before this ISO time are ineligible; None while forwarding is off."""
        now = now or datetime.now(timezone.utc)
        since = self.switch_on_time(enabled, now)
        if since is None:
            return None
        return max(since, (now - timedelta(seconds=max_age_seconds())).isoformat())
