"""T-494: the personal-trade tables live in the Tracker database, so they are migration 2 of the Tracker's ONE
numbered chain (trade_tracker.migrations.MIGRATIONS). A second chain on the same file would share PRAGMA user_version
and skip itself whenever the other chain had already reached its number."""
from __future__ import annotations

from pathlib import Path

from market_observability.sqlite_migrations import migrate


def ensure_personal_schema(database_path: str | Path):
    """Bring the Tracker database up to the latest schema (backup first), personal tables included."""
    from trade_tracker.migrations import MIGRATIONS
    return migrate(database_path, MIGRATIONS, foreign_keys=False)
