"""Atomic Drishti credit reservations across threads and processes (T-4117).

Before a billable request is sent, its estimate is reserved inside one `BEGIN IMMEDIATE` transaction that also checks
the run budget, the daily cap and the reserve floor. SQLite lets one writer hold that lock, so two workers racing for
the last credits are served one after the other: the second sees the first's reservation and is refused. The limits
count every open reservation and every sent call (answered, failed or UNRESOLVED), so a call whose outcome is unknown
is never assumed free.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from aiad.providers.drishti import store

OPEN = "reserved"


@dataclass(frozen=True)
class Limits:
    """What one reservation must fit inside.

    run_id: the client run reserving (its run budget counts only its own reservations); run_credits: what this run may
    spend; daily_credits: all runs together per UTC day; reserve_floor: the balance never goes below it; balance: the
    balance known at ledger row `balance_row` (the lower of Drishti's and our ledger's), or None (unknown)."""

    run_id: str
    run_credits: float
    daily_credits: float
    reserve_floor: float
    balance: float | None
    balance_row: int


def open_credits(con: sqlite3.Connection) -> float:
    """Credits held by reservations not yet settled, released or marked unresolved (every run and process)."""
    row = con.execute("SELECT COALESCE(SUM(estimated_credits), 0) FROM credit_reservations WHERE status = ?",
                      (OPEN,)).fetchone()
    return float(row[0])


def run_credits(con: sqlite3.Connection, run_id: str) -> float:
    """Credits one run has reserved, sent or left unresolved (released reservations cost nothing)."""
    row = con.execute("SELECT COALESCE(SUM(estimated_credits), 0) FROM credit_reservations WHERE run_id = ?"
                      " AND status != 'released'", (run_id,)).fetchone()
    return float(row[0])


def live_balance(con: sqlite3.Connection, balance: float | None, balance_row: int) -> float | None:
    """The balance now: the known balance less every request written since it was read and every open reservation
    (None when unknown). Upper-bound estimates, so it never over-states the balance."""
    if balance is None:
        return None
    return balance - store.estimated_after(con, balance_row) - open_credits(con)


def refusal(con: sqlite3.Connection, route: str, est: float, limits: Limits, now: datetime) -> str | None:
    """Why `est` more credits for `route` do not fit, or None when they fit. Reads only; `reserve` runs it under the
    write lock. A balance that is unknown always refuses (spending is never allowed without it)."""
    used = run_credits(con, limits.run_id)
    if used + est > limits.run_credits:
        return (f"{route} would cost up to {est:g} credits; this run has {limits.run_credits - used:g} left of its "
                f"{limits.run_credits:g}")
    today = store.estimated_since(con, store.day_start(now)) + open_credits(con)
    if today + est > limits.daily_credits:
        return f"{route} would pass today's cap of {limits.daily_credits:g} credits ({today:g} already used or held)"
    balance = live_balance(con, limits.balance, limits.balance_row)
    if balance is None:
        return (f"{route} costs credits but the Drishti balance has not been read, so the reserve of "
                f"{limits.reserve_floor:g} cannot be checked; nothing is sent")
    if balance - est < limits.reserve_floor:
        return f"{route} would take the balance ({balance:g}) below the reserve of {limits.reserve_floor:g}"
    return None


def reserve(con: sqlite3.Connection, *, request_id: str, route: str, params: dict, est: float, limits: Limits,
            now: datetime) -> str | None:
    """Check and hold `est` credits for one request in one write transaction: the refusal reason (nothing held) or
    None (held as `reserved`). Waits up to the connection's busy timeout for another writer."""
    con.execute("BEGIN IMMEDIATE")
    try:
        reason = refusal(con, route, est, limits, now)
        if reason is None:
            con.execute("INSERT INTO credit_reservations (request_id, run_id, endpoint, params, estimated_credits,"
                        " status, reserved_at) VALUES (?,?,?,?,?,?,?)",
                        (request_id, limits.run_id, route, json.dumps(store.safe_params(params), sort_keys=True,
                                                                      default=str), est, OPEN, store.utc(now)))
        con.execute("COMMIT")
        return reason
    except BaseException:
        con.execute("ROLLBACK")
        raise


def release(con: sqlite3.Connection, request_id: str, reason: str, now: datetime) -> None:
    """Free a reservation whose request was refused before it was sent (nothing is charged)."""
    con.execute("UPDATE credit_reservations SET status = 'released', closed_at = ?, note = ? WHERE request_id = ?",
                (store.utc(now), reason, request_id))


def close_sent(con: sqlite3.Connection, request_id: str, *, unresolved: bool, sent_at: datetime, now: datetime,
               provider_request_id: str | None, note: str | None) -> None:
    """Mark a sent request settled (an answer came back: charged at its estimate) or unresolved (no answer: counted as
    spent until reconcile matches Drishti's ledger). Runs in the caller's transaction, with its ledger row."""
    con.execute("UPDATE credit_reservations SET status = ?, sent_at = ?, closed_at = ?, provider_request_id = ?,"
                " note = ? WHERE request_id = ?",
                ("unresolved" if unresolved else "settled", store.utc(sent_at), None if unresolved else store.utc(now),
                 provider_request_id, note, request_id))
