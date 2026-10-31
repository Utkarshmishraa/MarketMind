"""Runtime settings the user changes from AIAD's UI (board T-159), stored in the AIAD database.

The machine's environment (/etc/aiad/aiad.env, written by the installer) stays the *default*; a value set
from the UI overrides it until it is reset, and takes effect without a reinstall or a restart because
readers look it up when they need it. Each change keeps the previous value and the time it was made.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from typing import Any

REQUEST_DETAIL_DAYS = "request_detail_days"
REQUEST_DETAIL_ENV = "AIAD_REQUEST_DETAIL_DAYS"
REQUEST_DETAIL_FALLBACK = 30
REQUEST_DETAIL_RANGE = (1, 365)
_PREFIX = "setting."


def _env_int(name: str, fallback: int, low: int, high: int) -> tuple[int, str]:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return fallback, "default"
    try:
        return min(high, max(low, int(raw))), "env"
    except ValueError:
        return fallback, "default"


def _stored(conn: sqlite3.Connection | None, key: str) -> dict[str, Any] | None:
    if conn is None:
        return None
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (_PREFIX + key,)).fetchone()
    except sqlite3.OperationalError:  # meta table not migrated yet
        return None
    if row is None:
        return None
    try:
        data = json.loads(row[0])
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("value") is not None else None


def request_detail_days(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """{"value", "source" (ui|env|default), "env_default", "changed_at", "previous"}."""
    low, high = REQUEST_DETAIL_RANGE
    env_value, env_source = _env_int(REQUEST_DETAIL_ENV, REQUEST_DETAIL_FALLBACK, low, high)
    stored = _stored(conn, REQUEST_DETAIL_DAYS)
    out = {"value": env_value, "source": env_source, "env_default": env_value, "changed_at": None, "previous": None,
           "range": [low, high]}
    if stored is not None:
        try:
            out.update(value=min(high, max(low, int(stored["value"]))), source="ui",
                       changed_at=stored.get("changed_at"), previous=stored.get("previous"))
        except (TypeError, ValueError):
            pass
    return out


def set_request_detail_days(conn: sqlite3.Connection, days: int | None) -> dict[str, Any]:
    """Persist a UI value (None resets to the environment default). Returns the new effective setting."""
    low, high = REQUEST_DETAIL_RANGE
    before = request_detail_days(conn)
    with conn:
        if days is None:
            conn.execute("DELETE FROM meta WHERE key = ?", (_PREFIX + REQUEST_DETAIL_DAYS,))
        else:
            if not low <= int(days) <= high:
                raise ValueError(f"request detail days must be between {low} and {high}")
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (_PREFIX + REQUEST_DETAIL_DAYS, json.dumps({
                    "value": int(days), "changed_at": datetime.now(UTC).isoformat(),
                    "previous": {"value": before["value"], "source": before["source"]}})),
            )
    return request_detail_days(conn)


# T-2502: Ask MarketMind's conversation history (ask_messages) is kept this many days, then deleted. An answer can name
# the owner's own positions, so nothing is kept forever. Machine environment only (no UI override); registry entry
# ops.aiad_ask_messages_days (core/config/settings_registry.yaml).
ASK_MESSAGES_ENV = "AIAD_ASK_MESSAGES_DAYS"
ASK_MESSAGES_FALLBACK = 30
ASK_MESSAGES_RANGE = (1, 365)


def ask_messages_days() -> dict[str, Any]:
    """{"value", "source" (env|default), "range"}."""
    low, high = ASK_MESSAGES_RANGE
    value, source = _env_int(ASK_MESSAGES_ENV, ASK_MESSAGES_FALLBACK, low, high)
    return {"value": value, "source": source, "range": [low, high]}
