"""T-503 (11a F7-08): server-side store for the Portfolio page's manual holdings.

Until T-503 the manual holdings table lived only in the browser (localStorage ``athena_portfolio_holdings``), so
every browser and the phone saw a different list and clearing site data lost it. This module keeps that list in
the shared Athena SQLite database (``wealth_db.connect_db()``: WAL + busy_timeout) and offers:

* ``read_rows()``      - the stored list. SQLite only: it never calls Kite, MCP or any network source.
* ``replace_rows()``   - atomic replace of the whole list (the page saves the full list on every edit).
* ``import_rows()``    - the one-time browser migration: merges the browser rows in, idempotently (a repeated or
                         concurrent import of the same browser list adds nothing), and records when the first
                         migration happened.
* ``lan_view()``       - D-31: a LAN/phone view keeps quantity and % fields only, no rupee values.

Row shape mirrors the page (PortfolioPage.jsx): id, instrument, name, isin, qty, avgCost, ltp, invested, curVal,
pnl, netChg (%), dayChg (%). Unknown fields are dropped; non-finite numbers are refused, never stored.
"""

from __future__ import annotations

import math
import re
from contextlib import contextmanager
import secrets
import sqlite3
from datetime import datetime, timezone

from src.services import wealth_db

DEFAULT_PORTFOLIO = "default"
MAX_ROWS = 2000

# Page field -> column. ``qty`` and the two % fields are not rupee values (D-31); the rest are.
NUMERIC_FIELDS = {
    "qty": "qty", "avgCost": "avg_cost", "ltp": "ltp", "invested": "invested", "curVal": "cur_val",
    "pnl": "pnl", "netChg": "net_chg", "dayChg": "day_chg",
}
TEXT_FIELDS = {"name": ("name", 200), "isin": ("isin", 12)}
RUPEE_FIELDS = ("avgCost", "ltp", "invested", "curVal", "pnl")
LAN_FIELDS = ("id", "instrument", "name", "isin", "qty", "netChg", "dayChg")

_INSTRUMENT = re.compile(r"^[A-Z0-9&\-_.: ]{1,40}$")
_ROW_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS manual_holdings (
        portfolio_id TEXT NOT NULL,
        id TEXT NOT NULL,
        position INTEGER NOT NULL,
        instrument TEXT NOT NULL,
        name TEXT, isin TEXT,
        qty REAL, avg_cost REAL, ltp REAL, invested REAL, cur_val REAL, pnl REAL, net_chg REAL, day_chg REAL,
        PRIMARY KEY (portfolio_id, id)
    )""",
    """CREATE TABLE IF NOT EXISTS manual_holdings_meta (
        portfolio_id TEXT PRIMARY KEY,
        updated_at TEXT,
        migrated_at TEXT
    )""",
)
_COLUMNS = ["id", "instrument", "name", "isin", *NUMERIC_FIELDS.values()]


class ManualHoldingsError(ValueError):
    """A request body the store refuses (bad shape, bad value, too many rows)."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connect():
    """One transaction on the shared DB (WAL + busy_timeout); committed on success, rolled back on error, closed."""
    conn = wealth_db.connect_db()
    try:
        with conn:
            for statement in _SCHEMA:
                conn.execute(statement)
            yield conn
    finally:
        conn.close()


def _number(value, field: str, index: int) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ManualHoldingsError(f"row {index}: {field} must be a number")
    try:
        number = float(value)
    except ValueError as exc:
        raise ManualHoldingsError(f"row {index}: {field} must be a number") from exc
    if not math.isfinite(number):
        raise ManualHoldingsError(f"row {index}: {field} must be a finite number")
    if field == "qty" and number < 0:
        raise ManualHoldingsError(f"row {index}: qty cannot be negative")
    return number


def normalize_rows(rows) -> list[dict]:
    """Validate and normalise a list of page rows; raises ManualHoldingsError on the first bad row."""
    if not isinstance(rows, list):
        raise ManualHoldingsError("Body must contain a 'rows' array.")
    if len(rows) > MAX_ROWS:
        raise ManualHoldingsError(f"At most {MAX_ROWS} rows are accepted.")
    clean: list[dict] = []
    seen_ids: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ManualHoldingsError(f"row {index}: must be an object")
        instrument = str(row.get("instrument") or "").strip().upper()
        if not _INSTRUMENT.match(instrument):
            raise ManualHoldingsError(f"row {index}: instrument is missing or invalid")
        row_id = str(row.get("id") or "").strip()
        if not _ROW_ID.match(row_id) or row_id in seen_ids:
            row_id = secrets.token_hex(8)  # missing, malformed or duplicate within the list: give the row its own id
        seen_ids.add(row_id)
        item: dict = {"id": row_id, "instrument": instrument}
        for field, (_, limit) in TEXT_FIELDS.items():
            text = "" if row.get(field) is None else str(row.get(field)).strip()[:limit]
            item[field] = text or None
        for field in NUMERIC_FIELDS:
            item[field] = _number(row.get(field), field, index)
        clean.append(item)
    return clean


def _row_values(portfolio_id: str, position: int, row: dict) -> tuple:
    return (portfolio_id, row["id"], position, row["instrument"], row["name"], row["isin"],
            *(row[field] for field in NUMERIC_FIELDS))


def _insert(conn: sqlite3.Connection, portfolio_id: str, start: int, rows: list[dict]) -> None:
    conn.executemany(
        "INSERT INTO manual_holdings (portfolio_id, id, position, instrument, name, isin, "
        "qty, avg_cost, ltp, invested, cur_val, pnl, net_chg, day_chg) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [_row_values(portfolio_id, start + offset, row) for offset, row in enumerate(rows)],
    )


def _select(conn: sqlite3.Connection, portfolio_id: str) -> list[dict]:
    cursor = conn.execute(
        f"SELECT {', '.join(_COLUMNS)} FROM manual_holdings WHERE portfolio_id = ? ORDER BY position, id",
        (portfolio_id,),
    )
    fields = ["id", "instrument", "name", "isin", *NUMERIC_FIELDS]
    return [dict(zip(fields, record)) for record in cursor.fetchall()]


def _meta(conn: sqlite3.Connection, portfolio_id: str) -> dict:
    record = conn.execute(
        "SELECT updated_at, migrated_at FROM manual_holdings_meta WHERE portfolio_id = ?", (portfolio_id,)
    ).fetchone()
    return {"updatedAt": record[0] if record else None, "migratedAt": record[1] if record else None}


def _touch(conn: sqlite3.Connection, portfolio_id: str, now: str, migrated: bool) -> None:
    conn.execute(
        "INSERT INTO manual_holdings_meta (portfolio_id, updated_at, migrated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(portfolio_id) DO UPDATE SET updated_at = excluded.updated_at, "
        "migrated_at = COALESCE(manual_holdings_meta.migrated_at, excluded.migrated_at)",
        (portfolio_id, now, now if migrated else None),
    )


def _payload(conn: sqlite3.Connection, portfolio_id: str) -> dict:
    rows = _select(conn, portfolio_id)
    return {"rows": rows, "count": len(rows), "source": "manual-store", **_meta(conn, portfolio_id)}


def read_rows(portfolio_id: str = DEFAULT_PORTFOLIO) -> dict:
    """The stored list with updatedAt/migratedAt. Reads SQLite only; never triggers a Kite or MCP sync."""
    with _connect() as conn:
        return _payload(conn, portfolio_id)


def replace_rows(rows, portfolio_id: str = DEFAULT_PORTFOLIO) -> dict:
    clean = normalize_rows(rows)
    with wealth_db.DB_WRITE_LOCK, _connect() as conn:
        conn.execute("DELETE FROM manual_holdings WHERE portfolio_id = ?", (portfolio_id,))
        _insert(conn, portfolio_id, 0, clean)
        _touch(conn, portfolio_id, _now(), migrated=False)
        return _payload(conn, portfolio_id)


def _same_holding(a: dict, b: dict) -> bool:
    return a["instrument"] == b["instrument"] and a["qty"] == b["qty"] and a["avgCost"] == b["avgCost"]


def import_rows(rows, portfolio_id: str = DEFAULT_PORTFOLIO) -> dict:
    """One-time browser migration. Rows already stored (same id, or the same instrument + qty + avg cost from
    another browser) are skipped, so repeating the import - a second tab, a retry - never duplicates a holding.
    The first import stamps migratedAt; later ones report alreadyMigrated=True."""
    clean = normalize_rows(rows)
    with wealth_db.DB_WRITE_LOCK, _connect() as conn:
        before = _meta(conn, portfolio_id)
        existing = _select(conn, portfolio_id)
        ids = {row["id"] for row in existing}
        fresh: list[dict] = []
        for row in clean:
            if row["id"] in ids or any(_same_holding(row, kept) for kept in existing):
                continue
            ids.add(row["id"])
            existing.append(row)
            fresh.append(row)
        _insert(conn, portfolio_id, len(existing) - len(fresh), fresh)
        _touch(conn, portfolio_id, _now(), migrated=True)
        result = _payload(conn, portfolio_id)
    return {**result, "imported": len(fresh), "skipped": len(clean) - len(fresh),
            "alreadyMigrated": before["migratedAt"] is not None}


def lan_view(payload: dict) -> dict:
    """D-31: over the LAN (before HTTPS) the portfolio shows quantity and % only - every rupee field is removed."""
    rows = [{field: row.get(field) for field in LAN_FIELDS} for row in payload.get("rows", [])]
    return {**payload, "rows": rows, "rupees": False}
