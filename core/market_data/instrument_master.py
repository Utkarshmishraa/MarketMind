"""Versioned instrument master (Data Foundation v1, master prompt 4.1; docs/transformation/README.md DF-1).

Kite publishes one instrument list per day and re-uses instrument tokens after contracts expire, so the day's list
alone cannot identify a past contract. Every COMPLETE daily list is folded into an append-only table: one row per
distinct (exchange, token, tradingsymbol, expiry, strike, type, lot size, tick size) with the first and last day it
was listed. A contract's token or lot-size change starts a new row; nothing is updated in place except ``last_seen``.
``as_of(day)`` answers what Kite listed on a past day, so replay and backtests use point-in-time identities.

Storage: ``<INSIGHT_DATA_CACHE>/instrument_master.sqlite3`` (WAL + busy_timeout, the project SQLite rule).
"""
from __future__ import annotations

import gzip
import os
import sqlite3
import threading
from datetime import date
from pathlib import Path
from typing import Iterable

from shared.observability.packed_read import packed_dicts

_SCHEMA = """
CREATE TABLE IF NOT EXISTS instrument_versions (
    exchange TEXT NOT NULL, instrument_token INTEGER NOT NULL, tradingsymbol TEXT NOT NULL, name TEXT,
    expiry TEXT NOT NULL DEFAULT '', strike REAL NOT NULL DEFAULT 0, instrument_type TEXT NOT NULL DEFAULT '',
    segment TEXT, lot_size INTEGER NOT NULL DEFAULT 0, tick_size REAL NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
    PRIMARY KEY (exchange, instrument_token, tradingsymbol, expiry, strike, instrument_type, lot_size, tick_size)
);
CREATE INDEX IF NOT EXISTS instrument_versions_symbol ON instrument_versions (exchange, tradingsymbol, first_seen);
CREATE INDEX IF NOT EXISTS instrument_versions_token ON instrument_versions (exchange, instrument_token, first_seen);
CREATE TABLE IF NOT EXISTS instrument_loads (
    exchange TEXT NOT NULL, day TEXT NOT NULL, rows INTEGER NOT NULL, loaded_at TEXT NOT NULL,
    PRIMARY KEY (exchange, day)
);
"""
_UPSERT = """
INSERT INTO instrument_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT (exchange, instrument_token, tradingsymbol, expiry, strike, instrument_type, lot_size, tick_size)
DO UPDATE SET last_seen = MAX(last_seen, excluded.last_seen), first_seen = MIN(first_seen, excluded.first_seen)
"""


def stock_list(rows: Iterable[dict]) -> list[dict]:
    """T-3610: the NSE stocks of a Kite NSE instrument list, one per symbol, sorted: {symbol, companyName}. Kite marks a
    cash-market stock or ETF as instrument_type EQ in segment NSE; an index has segment INDICES. A symbol with a series
    suffix (``-BE``, ``-SM`` ...) is a separate trade-for-trade or SME listing and is left out (the stock search lists
    the main series only). The Charts and Market insight search; no quote, no Kite call of its own."""
    seen: dict[str, dict] = {}
    for row in rows:
        symbol = str(row.get("tradingsymbol") or "").strip().upper()
        if (row.get("instrument_type") != "EQ" or row.get("segment") != "NSE" or not symbol or "-" in symbol
                or symbol in seen):
            continue
        seen[symbol] = {"symbol": symbol, "companyName": str(row.get("name") or "").strip()}
    return [seen[s] for s in sorted(seen)]


def _num(value, cast, default):
    try:
        return cast(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


MASTER_FILE = "instrument_master.sqlite3"   # its file in the service cache folder (kite.py folds into it; T-3792)


class InstrumentMaster:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")          # project SQLite rule: WAL + busy_timeout
        conn.execute("PRAGMA busy_timeout=30000")
        conn.row_factory = sqlite3.Row
        return conn

    def ingest(self, exchange: str, day: date, rows: Iterable[dict], loaded_at: str) -> int:
        """Fold one COMPLETE daily list in (idempotent: the same day twice changes nothing)."""
        d = day.isoformat()
        values = []
        for r in rows:
            token = _num(r.get("instrument_token"), int, None)
            symbol = (r.get("tradingsymbol") or "").strip()
            if token is None or not symbol:
                continue
            values.append((exchange, token, symbol, r.get("name") or None, r.get("expiry") or "",
                           _num(r.get("strike"), float, 0.0), r.get("instrument_type") or "", r.get("segment") or None,
                           _num(r.get("lot_size"), int, 0), _num(r.get("tick_size"), float, 0.0), d, d))
        with self._lock, self._connect() as conn:
            conn.executemany(_UPSERT, values)
            conn.execute("INSERT OR REPLACE INTO instrument_loads VALUES (?,?,?,?)", (exchange, d, len(values), loaded_at))
        return len(values)

    def as_of(self, exchange: str, day: date, tradingsymbol: str | None = None) -> list[dict]:
        """What Kite listed on ``day`` (first_seen <= day <= last_seen); optionally one tradingsymbol."""
        q = "SELECT * FROM instrument_versions WHERE exchange=? AND first_seen<=? AND last_seen>=?"
        args: list = [exchange, day.isoformat(), day.isoformat()]
        if tradingsymbol:
            q += " AND tradingsymbol=?"
            args.append(tradingsymbol)
        with self._connect() as conn:
            return packed_dicts(conn, q, tuple(args))   # T-4327: one SQLite step, not a turn per row

    def latest(self, exchange: str, tradingsymbol: str, day: date) -> list[dict]:
        """T-3792: the newest listing of ``tradingsymbol`` first seen on or before ``day`` (the stored list may end the
        session before ``day``: after a restart nothing of today is folded in yet); [] when it was never listed."""
        q = ("SELECT * FROM instrument_versions WHERE exchange=? AND tradingsymbol=? AND first_seen<=? "
             "ORDER BY last_seen DESC LIMIT 1")
        with self._connect() as conn:
            return packed_dicts(conn, q, (exchange, tradingsymbol, day.isoformat()))

    def token_history(self, exchange: str, instrument_token: int) -> list[dict]:
        """Every contract a token has meant, oldest first (Kite re-uses tokens after expiry)."""
        with self._connect() as conn:
            return packed_dicts(
                conn, "SELECT * FROM instrument_versions WHERE exchange=? AND instrument_token=? ORDER BY first_seen",
                (exchange, instrument_token))

    def status(self) -> dict:
        with self._connect() as conn:
            loads = conn.execute("SELECT exchange, COUNT(*) AS days, MIN(day) AS first, MAX(day) AS last, "
                                 "MAX(rows) AS rows FROM instrument_loads GROUP BY exchange").fetchall()
            versions = conn.execute("SELECT COUNT(*) FROM instrument_versions").fetchone()[0]
        return {"versions": versions, "exchanges": {r["exchange"]: {k: r[k] for k in ("days", "first", "last", "rows")}
                                                    for r in loads}}


def compress_old_dumps(cache_dir: Path, exchange: str, keep: Path) -> None:
    """Keep every complete daily dump (point-in-time evidence): compress all but the current one; drop a leftover
    'early' copy (T-1767 G3 #6: none is written any more, the list is a session day's). Never deletes a complete day."""
    for old in cache_dir.glob(f"instruments-{exchange}-*.csv"):
        if old == keep:
            continue
        if old.name.endswith("-early.csv"):
            old.unlink(missing_ok=True)           # a pre-open copy of an old calendar-day key, never complete
            continue
        target = old.with_suffix(".csv.gz")
        if not target.exists():
            # T-2494: the .gz appears only once it is complete. A copy cut off half-way used to leave a .gz that the
            # next run took as done ("exists") before deleting the only complete copy, the .csv.
            partial = target.with_name(target.name + ".part")
            with old.open("rb") as src, gzip.open(partial, "wb") as dst:
                dst.write(src.read())
            os.replace(partial, target)
        old.unlink(missing_ok=True)
