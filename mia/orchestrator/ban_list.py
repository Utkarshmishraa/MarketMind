"""F&O derivatives ban list store.

NSE publishes a daily F&O ban list; any stock on it may not have new position
opens.  This module persists that list in the Orchestrator database and
exposes a fast in-process check used by the idea-generation pipeline.

The ban list is replaced as a whole each day via ``set_ban_list()``.
``is_banned()`` is synchronous and cheap — it reads the last-set in-memory
snapshot so hot paths (intraday pass) incur no I/O.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

_DDL = """
CREATE TABLE IF NOT EXISTS fno_ban_list (
    symbol      TEXT    NOT NULL,
    as_of_date  TEXT    NOT NULL,
    source      TEXT    NOT NULL DEFAULT 'MANUAL',
    added_at    TEXT    NOT NULL,
    PRIMARY KEY (symbol, as_of_date)
);
CREATE INDEX IF NOT EXISTS fno_ban_list_date ON fno_ban_list (as_of_date);
-- One row per date a list was loaded (also when it bans nothing), so "no bans" differs from "never loaded".
CREATE TABLE IF NOT EXISTS fno_ban_list_loads (
    as_of_date  TEXT    PRIMARY KEY,
    source      TEXT    NOT NULL,
    symbols     INTEGER NOT NULL,
    loaded_at   TEXT    NOT NULL
);
"""


SYMBOL_PATTERN = re.compile(r"[A-Z0-9&\-]{1,32}")
MAX_SYMBOLS = 500
SOURCES = ("NSE", "MANUAL")


def normalise_symbols(raw) -> list[str]:
    """T-216: validate a posted list (uppercase A-Z0-9&- only, <=32 chars, <=500 unique); ValueError otherwise.
    Empty is valid: "no securities in ban" is a real list and is recorded in the load ledger."""
    if not isinstance(raw, (list, tuple)):
        raise ValueError("symbols must be a list")
    seen: dict[str, None] = {}
    for item in raw:
        symbol = str(item).strip().upper()
        if not SYMBOL_PATTERN.fullmatch(symbol):
            raise ValueError(f"invalid symbol {str(item)[:40]!r} (A-Z, 0-9, & and - only, max 32 characters)")
        seen[symbol] = None
    if len(seen) > MAX_SYMBOLS:
        raise ValueError(f"too many symbols ({len(seen)}, max {MAX_SYMBOLS})")
    return list(seen)


IST = timezone(timedelta(hours=5, minutes=30))


def ist_today() -> date:
    """F-7: the ban list is an NSE trading-day list; "today" is the IST date, never the host's local date."""
    return datetime.now(IST).date()


class BanListStore:
    """Thin SQLite-backed store for the NSE F&O derivatives ban list."""

    def __init__(self, database_path: Path) -> None:
        self._db = Path(database_path)
        self._cache: tuple[date, frozenset[str]] | None = None  # (as_of, banned_symbols)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self._db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 30000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(_DDL)

    def set_ban_list(self, symbols: list[str], as_of: date, source: str = "MANUAL") -> None:
        """Replace the ban list for *as_of* date.  Existing rows for that date
        are deleted and new ones inserted atomically."""
        added_at = datetime.now(timezone.utc).isoformat()
        date_str = as_of.isoformat()
        with self._connect() as conn:
            conn.execute("DELETE FROM fno_ban_list WHERE as_of_date = ?", (date_str,))
            conn.executemany(
                "INSERT INTO fno_ban_list (symbol, as_of_date, source, added_at) VALUES (?, ?, ?, ?)",
                [(s.upper().strip(), date_str, source, added_at) for s in symbols if s.strip()],
            )
            conn.execute("INSERT OR REPLACE INTO fno_ban_list_loads (as_of_date, source, symbols, loaded_at) "
                         "VALUES (?, ?, ?, ?)", (date_str, source, len([s for s in symbols if s.strip()]), added_at))
        # Invalidate cache so next call picks up the new list.
        self._cache = None

    def banned_symbols(self, as_of: date | None = None) -> frozenset[str]:
        """Return the set of banned symbols for *as_of* (today if omitted).

        The result is cached in memory until the next ``set_ban_list()`` call.
        """
        target = as_of or ist_today()
        if self._cache and self._cache[0] == target:
            return self._cache[1]
        date_str = target.isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT symbol FROM fno_ban_list WHERE as_of_date = ?", (date_str,)
            ).fetchall()
        result = frozenset(r["symbol"] for r in rows)
        self._cache = (target, result)
        return result

    def loaded(self, as_of: date) -> bool:
        """True when a ban list (possibly empty) was loaded for *as_of*; False means the status is unknown."""
        with self._connect() as conn:
            conn.executescript(_DDL)
            return conn.execute("SELECT 1 FROM fno_ban_list_loads WHERE as_of_date = ?",
                                (as_of.isoformat(),)).fetchone() is not None

    def list_loads(self, limit: int = 30) -> list[dict]:
        """Recent load-ledger rows (also lists that ban nothing), newest date first."""
        with self._connect() as conn:
            conn.executescript(_DDL)
            rows = conn.execute("SELECT as_of_date, source, symbols, loaded_at FROM fno_ban_list_loads "
                                "ORDER BY as_of_date DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def is_banned(self, symbol: str, as_of: date | None = None) -> bool:
        """Return True if *symbol* is in the F&O ban list for *as_of*."""
        return symbol.upper().strip() in self.banned_symbols(as_of)

    def list_all(self, limit: int = 90) -> list[dict]:
        """Return recent ban list entries, newest date first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT symbol, as_of_date, source, added_at FROM fno_ban_list "
                "ORDER BY as_of_date DESC, symbol ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
