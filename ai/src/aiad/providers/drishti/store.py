"""The Drishti database (T-4117): the append-only credit ledger, the atomic credit reservations and the answer cache.

One file, drishti.sqlite3 (settings.db_path), opened only through aiad.knowledge.store.connect_db (WAL + busy_timeout),
so every thread and process shares one write lock. The ledger has one row per request sent and one per answer served
from the cache (`from_cache`, 0 credits), plus reconcile rows that record what Drishti's own ledger says a request or a
run really cost. Ledger rows are never updated or deleted (triggers); a later fact is a new row with the same request
id. A reservation only moves forward (reserved -> settled | released | unresolved; unresolved -> reconciled).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from aiad.knowledge.store import connect_db
from aiad.providers.drishti import settings

IST = timezone(timedelta(hours=5, minutes=30), "IST")   # the ledger's second stamp, for a person reading it
SECRET_PARAMS = {"api_key", "key", "token", "x-api-key"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS credit_ledger (
  id INTEGER PRIMARY KEY, at_utc TEXT NOT NULL, at_ist TEXT NOT NULL, endpoint TEXT NOT NULL, purpose TEXT NOT NULL,
  module TEXT NOT NULL, request_id TEXT NOT NULL, params TEXT NOT NULL, http_status INTEGER,
  estimated_credits REAL NOT NULL, actual_credits REAL, balance_before REAL, balance_after REAL, ticket TEXT NOT NULL,
  duration_ms INTEGER, error TEXT, from_cache INTEGER NOT NULL DEFAULT 0, provider_request_id TEXT, outcome TEXT);
CREATE INDEX IF NOT EXISTS credit_ledger_at ON credit_ledger (at_utc, purpose);
CREATE INDEX IF NOT EXISTS credit_ledger_request ON credit_ledger (request_id);
CREATE TRIGGER IF NOT EXISTS credit_ledger_no_update BEFORE UPDATE ON credit_ledger
  BEGIN SELECT RAISE(ABORT, 'credit ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS credit_ledger_no_delete BEFORE DELETE ON credit_ledger
  BEGIN SELECT RAISE(ABORT, 'credit ledger is append-only'); END;
CREATE TABLE IF NOT EXISTS credit_reservations (
  request_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, endpoint TEXT NOT NULL, params TEXT NOT NULL,
  estimated_credits REAL NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('reserved', 'settled', 'released', 'unresolved', 'reconciled')),
  reserved_at TEXT NOT NULL, sent_at TEXT, closed_at TEXT, actual_credits REAL, provider_request_id TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS credit_reservations_status ON credit_reservations (status, reserved_at);
CREATE INDEX IF NOT EXISTS credit_reservations_run ON credit_reservations (run_id, status);
CREATE TRIGGER IF NOT EXISTS credit_reservations_forward_only BEFORE UPDATE OF status ON credit_reservations
  WHEN NOT ((OLD.status = 'reserved' AND NEW.status IN ('settled', 'released', 'unresolved'))
         OR (OLD.status = 'unresolved' AND NEW.status = 'reconciled'))
  BEGIN SELECT RAISE(ABORT, 'a credit reservation only moves forward'); END;
CREATE TRIGGER IF NOT EXISTS credit_reservations_no_delete BEFORE DELETE ON credit_reservations
  BEGIN SELECT RAISE(ABORT, 'credit reservations are never deleted'); END;
CREATE TABLE IF NOT EXISTS answers (
  key TEXT PRIMARY KEY, endpoint TEXT NOT NULL, params TEXT NOT NULL, fetched_at TEXT NOT NULL, body TEXT NOT NULL);
"""


def connect(path: Path | None = None, timeout: float = 30.0) -> sqlite3.Connection:
    """The Drishti database, its tables made when missing. `isolation_level=None`: transactions are explicit
    (BEGIN IMMEDIATE in reserve.py), so no implicit transaction ever holds the lock between calls."""
    target = path or settings.db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    con = connect_db(str(target), timeout=timeout)
    con.isolation_level = None
    con.executescript(SCHEMA)
    return con


def utc(at: datetime) -> str:
    """A time as the ISO UTC text the tables store (milliseconds), so stored times compare as text."""
    return at.astimezone(UTC).isoformat(timespec="milliseconds")


def day_start(at: datetime) -> str:
    """The start of the UTC day of `at` (Drishti's daily limits reset at 00:00 UTC), as stored text."""
    return utc(at.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0))


def safe_params(params: dict | None) -> dict:
    """Request parameters without any secret-named one."""
    return {k: v for k, v in (params or {}).items() if str(k).lower() not in SECRET_PARAMS}


def record(con: sqlite3.Connection, *, endpoint: str, purpose: str, module: str, request_id: str, params: dict | None,
           estimated: float, ticket: str, at: datetime, http_status: int | None = None, actual: float | None = None,
           balance_before: float | None = None, balance_after: float | None = None, duration_ms: int | None = None,
           error: str | None = None, from_cache: bool = False, provider_request_id: str | None = None,
           outcome: str | None = None) -> None:
    """Append one ledger row (params without secrets). `outcome` is answered | failed | unresolved | cache | reconciled.
    Runs in the caller's transaction when one is open."""
    con.execute(
        "INSERT INTO credit_ledger (at_utc, at_ist, endpoint, purpose, module, request_id, params, http_status,"
        " estimated_credits, actual_credits, balance_before, balance_after, ticket, duration_ms, error, from_cache,"
        " provider_request_id, outcome) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (utc(at), at.astimezone(IST).isoformat(timespec="seconds"), endpoint, purpose, module, request_id,
         json.dumps(safe_params(params), sort_keys=True, default=str), http_status, estimated, actual, balance_before,
         balance_after, ticket, duration_ms, error, int(from_cache), provider_request_id, outcome))


def estimated_since(con: sqlite3.Connection, since: str) -> float:
    """Credits estimated for requests sent since a stored UTC time (reconcile rows are not requests)."""
    row = con.execute("SELECT COALESCE(SUM(estimated_credits), 0) FROM credit_ledger WHERE at_utc >= ?"
                      " AND purpose != 'reconcile'", (since,)).fetchone()
    return float(row[0])


def sent_since(con: sqlite3.Connection, since: str) -> int:
    """Requests really sent since a stored UTC time (answers from the cache were never sent)."""
    row = con.execute("SELECT COUNT(*) FROM credit_ledger WHERE at_utc >= ? AND purpose != 'reconcile'"
                      " AND from_cache = 0", (since,)).fetchone()
    return int(row[0])


def last_id(con: sqlite3.Connection) -> int:
    """The newest ledger row id (0 when empty): a balance read is tied to it, so later rows count against it."""
    return int(con.execute("SELECT COALESCE(MAX(id), 0) FROM credit_ledger").fetchone()[0])


def estimated_after(con: sqlite3.Connection, row_id: int) -> float:
    """Credits estimated for requests written after ledger row `row_id`, by every run and process."""
    row = con.execute("SELECT COALESCE(SUM(estimated_credits), 0) FROM credit_ledger WHERE id > ?"
                      " AND purpose != 'reconcile'", (row_id,)).fetchone()
    return float(row[0])


def spent_total(con: sqlite3.Connection) -> float:
    """Credits spent from the grant by our own ledger: the upper-bound estimate of every request sent (answered,
    failed or unresolved), so our side never under-counts; the lower balance of the two sides is the one used."""
    return estimated_since(con, "0000")
