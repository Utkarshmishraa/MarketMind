"""Match UNRESOLVED Drishti calls against Drishti's own ledger (T-4117).

A call is UNRESOLVED when it was sent but no answer came back (timeout or transport error): it may or may not have
been charged. Drishti's ledger (`GET /v1/account/ledger`, free) lists every debit with its `request_id`, `route_id`,
`amount`, `balance_after` and `created_at`. We send our own request id as `X-Request-ID`; whether Drishti adopts it is
NOT verified, so matching tries it first, then route and time:

1. Exact: a debit whose `request_id` is ours.
2. Route and time: the debits of the call's route (ROUTE_IDS, seen in the 19 Nov 2026 ledger) created from BEFORE
   before the send to AFTER after it, not claimed by another call, costing no more than the estimate. Exactly one such
   debit and no other request of ours to that route in the window is a match.
3. No debit: no candidate, the ledger page reaches back past the window, and the window closed SETTLE ago: charged 0.
4. Anything else stays UNRESOLVED, counted as spent at its estimate; the reason is logged.

Reservations still `reserved` after STALE (the process stopped between reserving and closing) are first marked
UNRESOLVED with a ledger row, so a crash never leaves credits counted as free.
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from aiad.providers.drishti import store
from aiad.providers.drishti.contracts import parse_time

if TYPE_CHECKING:
    from aiad.providers.drishti.client import DrishtiClient

LEDGER = "/v1/account/ledger"
PAGE = 200                          # the most rows one ledger request returns (free)
BEFORE = timedelta(seconds=60)      # clock difference between this PC and Drishti
AFTER = timedelta(seconds=80)       # the client timeout (20 s) plus the same clock allowance
SETTLE = timedelta(minutes=5)       # how long after the window a missing debit counts as "not charged"
STALE = timedelta(minutes=15)       # a reservation held this long belongs to a process that stopped
ROUTE_IDS = {
    "/v1/news": "news_feed", "/v1/announcements": "announcements_summary", "/v1/earnings": "earnings_summary",
    "/v1/concalls": "concalls", "/v1/block-deals": "block_deals_feed", "/v1/alerts": "alerts",
    "/v1/symbols/metadata": "symbol_metadata",
}
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Call:
    request_id: str
    endpoint: str
    estimated: float
    sent_at: datetime


@dataclass(frozen=True)
class Debit:
    """One debit row of Drishti's ledger (account fields are never kept)."""

    request_id: str
    route_id: str | None
    amount: float
    balance_after: float | None
    created_at: datetime


@dataclass(frozen=True)
class Match:
    call: Call
    outcome: str            # matched | no debit | unresolved
    actual: float | None
    debit: Debit | None
    note: str


def debits(rows: list[Any]) -> list[Debit]:
    """The debit rows of a ledger answer, without account fields; unreadable rows are skipped."""
    out = []
    for r in rows:
        at = parse_time(r.get("created_at")) if isinstance(r, dict) else None
        if at is None or r.get("entry_type") != "debit" or not isinstance(r.get("amount"), (int, float)):
            continue
        after = r.get("balance_after")
        out.append(Debit(str(r.get("request_id") or ""), r.get("route_id"), abs(float(r["amount"])),
                         float(after) if isinstance(after, (int, float)) else None, at))
    return out


def match(calls: list[Call], found: list[Debit], *, others: dict[str, list[datetime]], claimed: set[str],
          complete_since: datetime | None, now: datetime) -> list[Match]:
    """Match each UNRESOLVED call to at most one debit (rules in the module text). Pure: writes nothing."""
    taken = set(claimed)
    out = []
    for call in calls:
        exact = [d for d in found if d.request_id == call.request_id and d.request_id not in taken]
        if exact:
            taken.add(exact[0].request_id)
            out.append(Match(call, "matched", exact[0].amount, exact[0], "Drishti ledger row with our request id"))
            continue
        route_id = ROUTE_IDS.get(call.endpoint)
        if route_id is None:
            out.append(Match(call, "unresolved", None, None, f"no known Drishti route id for {call.endpoint}"))
            continue
        start, end = call.sent_at - BEFORE, call.sent_at + AFTER
        cands = [d for d in found if d.route_id == route_id and d.request_id not in taken
                 and start <= d.created_at <= end and d.amount <= call.estimated + 1e-9]
        crowd = [t for t in others.get(call.endpoint, []) if start <= t <= end]
        if not cands:
            if complete_since is not None and complete_since <= start and now >= end + SETTLE:
                out.append(Match(call, "no debit", 0.0, None, "no Drishti debit for this route in the window"))
            else:
                out.append(Match(call, "unresolved", None, None, "Drishti's ledger does not cover the window yet"))
        elif len(cands) == 1 and not crowd:
            taken.add(cands[0].request_id)
            out.append(Match(call, "matched", cands[0].amount, cands[0], "the one debit of this route in the window"))
        else:
            out.append(Match(call, "unresolved", None, None, f"{len(cands)} debits and {len(crowd)} other requests "
                             "of ours to this route in the window: ambiguous"))
    return out


def mark_stale(con: sqlite3.Connection, *, now: datetime, module: str, ticket: str) -> int:
    """Mark reservations held longer than STALE as UNRESOLVED, each with a ledger row; returns how many."""
    rows = con.execute("SELECT request_id, endpoint, estimated_credits, reserved_at FROM credit_reservations"
                       " WHERE status = 'reserved' AND reserved_at < ?", (store.utc(now - STALE),)).fetchall()
    if not rows:
        return 0
    note = "the process stopped after reserving; the outcome is unknown"
    con.execute("BEGIN IMMEDIATE")
    try:
        for rid, endpoint, est, reserved_at in rows:
            con.execute("UPDATE credit_reservations SET status = 'unresolved', sent_at = ?, note = ?"
                        " WHERE request_id = ? AND status = 'reserved'", (reserved_at, note, rid))
            store.record(con, endpoint=endpoint, purpose="stale reservation", module=module, request_id=rid,
                         params=None, estimated=est, ticket=ticket, error=note, outcome="unresolved", at=now)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return len(rows)


def _pending(con: sqlite3.Connection) -> list[Call]:
    rows = con.execute("SELECT request_id, endpoint, estimated_credits, COALESCE(sent_at, reserved_at)"
                       " FROM credit_reservations WHERE status = 'unresolved' ORDER BY reserved_at").fetchall()
    return [Call(r[0], r[1], float(r[2]), datetime.fromisoformat(r[3])) for r in rows]


def _others(con: sqlite3.Connection, pending: list[Call]) -> dict[str, list[datetime]]:
    ids = {c.request_id for c in pending}
    out: dict[str, list[datetime]] = {}
    for c in pending:
        if c.endpoint not in out:
            rows = con.execute("SELECT request_id, sent_at FROM credit_reservations WHERE endpoint = ?"
                               " AND sent_at IS NOT NULL AND status != 'released'", (c.endpoint,)).fetchall()
            out[c.endpoint] = [datetime.fromisoformat(t) for rid, t in rows if rid not in ids]
    return out


def _claimed(con: sqlite3.Connection) -> set[str]:
    rows = con.execute("SELECT provider_request_id FROM credit_reservations WHERE provider_request_id IS NOT NULL")
    return {r[0] for r in rows}


def run(client: DrishtiClient) -> list[Match]:
    """Reconcile every UNRESOLVED call against Drishti's ledger (one free request when any is pending). Each match gets
    a `reconcile` ledger row with the real debit and closes its reservation as `reconciled`; the rest stay
    UNRESOLVED (counted at their estimate). Raises Refused / Failed when the free ledger request cannot be made."""
    con, now, b = client.con, client.clock(), client.budget
    mark_stale(con, now=now, module=client.module, ticket=b.ticket)
    pending = _pending(con)
    if not pending:
        return []
    body = client.get(LEDGER, {"limit": PAGE}, purpose="reconcile unresolved calls", refresh=True)
    rows = body.get("data") if isinstance(body, dict) else None
    rows = rows if isinstance(rows, list) else []
    found = debits(rows)
    oldest = min((d.created_at for d in found), default=None)
    complete = datetime.min.replace(tzinfo=UTC) if len(rows) < PAGE else oldest
    results = match(pending, found, others=_others(con, pending), claimed=_claimed(con), complete_since=complete,
                    now=now)
    for m in results:
        if m.outcome == "unresolved":
            log.warning("drishti_call_still_unresolved request=%s route=%s reason=%s", m.call.request_id[:8],
                        m.call.endpoint, m.note)
            continue
        pid = m.debit.request_id if m.debit else None
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("UPDATE credit_reservations SET status = 'reconciled', closed_at = ?, actual_credits = ?,"
                        " provider_request_id = ?, note = ? WHERE request_id = ?",
                        (store.utc(now), m.actual, pid, m.note, m.call.request_id))
            store.record(con, endpoint=m.call.endpoint, purpose="reconcile", module=client.module,
                         request_id=m.call.request_id, params=None, estimated=0.0, actual=m.actual,
                         balance_after=m.debit.balance_after if m.debit else None, ticket=b.ticket,
                         provider_request_id=pid, outcome="reconciled", at=now)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        log.info("drishti_call_reconciled request=%s route=%s outcome=%s real=%g estimated=%g", m.call.request_id[:8],
                 m.call.endpoint, m.outcome, m.actual or 0.0, m.call.estimated)
    return results


def finish(client: DrishtiClient) -> dict[str, Any]:
    """End a spending run: reconcile its UNRESOLVED calls, then read the balance again and record the real debit next
    to the estimate (both free). Never raises: a step that cannot be done is said in the answer and logged."""
    out: dict[str, Any] = {"estimated": client.budget.spent, "real": None, "unresolved_left": None, "problems": []}
    try:
        out["unresolved_left"] = sum(1 for m in run(client) if m.outcome == "unresolved")
    except Exception as exc:  # noqa: BLE001 - said in the answer and the log, never swallowed
        out["problems"].append(f"reconcile: {exc}")
        log.warning("drishti_reconcile_failed reason=%s", exc)
    try:
        out["real"] = client.close_balance()
    except Exception as exc:  # noqa: BLE001 - as above
        out["problems"].append(f"balance after the run: {exc}")
        log.warning("drishti_balance_after_run_failed reason=%s", exc)
    return out
