"""The ONE Drishti client (T-4117). Nothing else in the repository talks to Drishti.

Each `get`:
1. answers from the answer cache when the same request (route + params) was made before: 0 credits, a `cache` ledger
   row, nothing sent;
2. prices the call from the published table (costs.estimate) BEFORE anything is sent; an unpriced call is refused;
3. reserves the estimate atomically across threads and processes (reserve.reserve, BEGIN IMMEDIATE) against the run
   budget, the daily cap and the reserve floor; a balance that was never read refuses every billable call. A free route
   reserves nothing, so no credit limit ever stops it;
4. paces it to the plan's 10 a minute and 1,000 a day (pacer.py);
5. sends it ONCE (no retries anywhere: the transport has retries=0 and nothing loops; a retried billed request could
   be charged twice) and writes the ledger row in the same commit as the reservation's close;
6. redacts every secret-named field (and any copy of our key) from the answer before it is stored or returned:
   Drishti's own ledger route echoes the API key.

A lost answer (no HTTP status) leaves the reservation UNRESOLVED: counted as spent at its estimate until reconcile.py
matches Drishti's ledger. Each thread uses its own connection to the one database (SQLite's write lock is the
cross-thread and cross-process guard).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from aiad.providers.drishti import costs, pacer, reserve, settings, store

BASE = "https://developers.manasija.in"   # D1 / D8 https://drishti.manasija.in/docs/guides/authentication
TIMEOUT_S = 20.0
USAGE = "/v1/account/usage"               # free: the provider's own balance
KEY_HEADER = "X-API-Key"                  # D8
REQUEST_ID = "X-Request-ID"               # our id of each request; Drishti's echo, if any, is recorded
SECRET_NAME = re.compile(r"(api_?key|token|secret|password|authorization|cookie)$", re.IGNORECASE)
HIDDEN = "[hidden]"
log = logging.getLogger(__name__)   # routed through shared logging by the service setup (aiad.central_logs)


class Refused(RuntimeError):
    """The guard stopped a call before it was sent; the message says why in plain words."""


class Failed(Refused):
    """The call was sent once and failed (HTTP error or no answer); it is in the ledger and is never retried."""


@dataclass
class Budget:
    """What a run may spend: its own budget, the daily cap across runs and the reserve floor of the balance."""

    run_credits: float
    daily_credits: float
    reserve_floor: float
    ticket: str
    spent: float = field(default=0.0)   # estimated credits sent in this run


def redact(value: Any, key: str | None = None) -> Any:
    """A copy of a JSON value with every field named like a secret hidden, and any text holding `key` hidden."""
    if isinstance(value, dict):
        return {k: (HIDDEN if SECRET_NAME.search(str(k)) else redact(v, key)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, key) for v in value]
    if isinstance(value, str) and key and key in value:
        return value.replace(key, HIDDEN)
    return value


def utc_now() -> datetime:
    return datetime.now(UTC)


class DrishtiClient:
    """The guarded Drishti client: priced, reserved, paced, cached, logged and never retried."""

    def __init__(self, budget: Budget, *, http: httpx.Client | None = None, db: Path | None = None,
                 clock: Callable[[], datetime] = utc_now, pace: pacer.Pacer | None = None, module: str = __name__,
                 key: str | None = None) -> None:
        """`http`: tests pass a fake (httpx.MockTransport); default: Drishti with the key from settings.api_key(), or
        none at all when there is no key (every call is then refused, nothing is sent). `db`: the Drishti database
        (default settings.db_path())."""
        self.budget, self.clock, self.module = budget, clock, module
        self.db = db or settings.db_path()
        self._key = key if key is not None else (None if http is not None else settings.api_key())
        if http is None and self._key:
            http = httpx.Client(base_url=BASE, timeout=TIMEOUT_S, headers={KEY_HEADER: self._key},
                                transport=httpx.HTTPTransport(retries=0))
        self.http = http
        self._local = threading.local()
        self.pacer = pace or pacer.Pacer(clock=clock, sent_today=lambda since: store.sent_since(self.con, since))
        self.run_id = uuid.uuid4().hex
        self.balance: float | None = None        # the known balance at ledger row `balance_row`; None = not read
        self.balance_row = store.last_id(self.con)
        self.opened_with: float | None = None    # Drishti's own balance when this run opened

    @property
    def con(self) -> sqlite3.Connection:
        """This thread's connection to the Drishti database."""
        con = getattr(self._local, "con", None)
        if con is None:
            con = self._local.con = store.connect(self.db)
        return con

    def close(self) -> None:
        con = getattr(self._local, "con", None)
        if con is not None:
            con.close()
            self._local.con = None

    def limits(self) -> reserve.Limits:
        b = self.budget
        return reserve.Limits(self.run_id, b.run_credits, b.daily_credits, b.reserve_floor, self.balance,
                              self.balance_row)

    def price(self, route: str, params: dict[str, Any] | None) -> float:
        """The published upper-bound cost of one call, or Refused when it cannot be priced (nothing sent)."""
        try:
            return costs.estimate(route, params)
        except costs.Unpriced as exc:
            raise Refused(str(exc)) from exc

    def check(self, route: str, params: dict[str, Any] | None) -> float:
        """The estimate, or Refused with the reason; a preview that sends and holds nothing."""
        est = self.price(route, params)
        if est > 0 and (reason := reserve.refusal(self.con, route, est, self.limits(), self.clock())):
            raise Refused(reason)
        return est

    def _reserve(self, rid: str, route: str, params: dict[str, Any], est: float) -> None:
        if est == 0:
            return   # a free route holds nothing: no credit limit ever stops it
        try:
            reason = reserve.reserve(self.con, request_id=rid, route=route, params=params, est=est,
                                     limits=self.limits(), now=self.clock())
        except sqlite3.Error as exc:
            raise Refused(f"{route}: the credit ledger could not be locked ({exc}), so nothing is sent") from exc
        if reason:
            log.warning("drishti_refused route=%s reason=%s", route, reason)
            raise Refused(reason)

    def _send(self, route: str, params: dict[str, Any], rid: str) -> tuple[int | None, Any, str | None, str | None]:
        """The one request: (HTTP status or None, JSON body or None, error or None, Drishti's request id). Status None
        means no answer came back: the outcome is unknown."""
        status, body, error, pid = None, None, None, None
        try:
            resp = self.http.get(route, params=params or None, headers={REQUEST_ID: rid})
            status, pid = resp.status_code, resp.headers.get(REQUEST_ID)
            if resp.headers.get("content-type", "").startswith("application/json"):
                body = resp.json()
            if status >= 400:
                error = f"HTTP {status}"
        except httpx.HTTPError as exc:
            error = type(exc).__name__
        except ValueError:
            error = "the answer was not readable JSON"
        return status, body, error, pid

    def _cached(self, cache_key: str, route: str, params: dict[str, Any], purpose: str) -> tuple[bool, Any]:
        hit = self.con.execute("SELECT body FROM answers WHERE key = ?", (cache_key,)).fetchone()
        if hit is None:
            return False, None
        store.record(self.con, endpoint=route, purpose=purpose, module=self.module, request_id=uuid.uuid4().hex,
                     params=params, estimated=0.0, actual=0.0, ticket=self.budget.ticket, at=self.clock(),
                     from_cache=True, outcome="cache")
        return True, json.loads(hit[0])

    def get(self, route: str, params: dict[str, Any] | None = None, *, purpose: str, refresh: bool = False) -> Any:
        """GET one Drishti route (see the module text). Raises Refused when stopped before sending (the reservation
        released), Failed when the one request failed (charged at its estimate; UNRESOLVED when no answer came)."""
        params = dict(params or {})
        cache_key = hashlib.sha256(json.dumps([route, params], sort_keys=True, default=str).encode()).hexdigest()
        if not refresh:
            found, stored = self._cached(cache_key, route, params, purpose)
            if found:
                return stored   # already paid for once: never asked again
        est, rid = self.price(route, params), uuid.uuid4().hex
        if self.http is None:
            raise Refused(f"{route}: no Drishti key is configured ({settings.KEY_FILE_ENV}), so nothing is sent")
        self._reserve(rid, route, params, est)
        try:
            self.pacer.wait(route)
        except pacer.DayFull as exc:
            if est > 0:
                reserve.release(self.con, rid, str(exc), self.clock())
            raise Refused(str(exc)) from exc
        sent_at, started = self.clock(), time.monotonic()
        status, body, error, pid = self._send(route, params, rid)
        body = redact(body, self._key)   # never kept or returned with a secret in it
        self.pacer.sent()
        unresolved = status is None and est > 0
        con = self.con
        con.execute("BEGIN IMMEDIATE")
        try:
            if est > 0:
                reserve.close_sent(con, rid, unresolved=unresolved, sent_at=sent_at, now=self.clock(),
                                   provider_request_id=pid, note=error)
            store.record(con, endpoint=route, purpose=purpose, module=self.module, request_id=rid, params=params,
                         estimated=est, ticket=self.budget.ticket, http_status=status, at=self.clock(),
                         duration_ms=int((time.monotonic() - started) * 1000), error=error, provider_request_id=pid,
                         outcome="unresolved" if unresolved else ("failed" if error else "answered"))
            if not error:
                con.execute("INSERT OR REPLACE INTO answers VALUES (?,?,?,?,?)",
                            (cache_key, route, json.dumps(params, sort_keys=True, default=str),
                             store.utc(self.clock()), json.dumps(body)))
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        self.budget.spent += est   # counted as sent whatever happened: the guard never under-counts
        if est > 0:
            self.warn_spent()
        if unresolved:
            raise Failed(f"{route} failed: {error}; the outcome is unknown, so it stays UNRESOLVED at {est:g} credits "
                         "until reconcile matches Drishti's ledger (recorded; not retried)")
        if error:
            raise Failed(f"{route} failed: {error} (recorded; not retried)")
        return body

    def provider_balance(self, purpose: str) -> float:
        """The balance Drishti reports now (free, never from the cache); Refused when it cannot be read."""
        try:
            body = self.get(USAGE, purpose=purpose, refresh=True)
            return float(body["data"]["balance"])
        except (Refused, KeyError, TypeError, ValueError) as exc:
            raise Refused(f"the Drishti balance could not be read ({exc}), so nothing is spent") from exc

    def _own_balance(self, row: int) -> float:
        """The grant less our ledger's spend up to ledger row `row`."""
        return settings.grant() - (store.spent_total(self.con) - store.estimated_after(self.con, row))

    def open_balance(self) -> float:
        """Before spending: the lower of Drishti's balance and the grant less our ledger (owner 19 Nov 2026: when they
        differ, trust the lower), so the reserve floor holds even when either side is behind."""
        row = store.last_id(self.con)   # taken before the read: a row written meanwhile is counted, not missed
        provider = self.provider_balance("balance before spending")
        own = self._own_balance(row)
        self.balance, self.balance_row, self.opened_with = min(provider, own), row, provider
        log.info("drishti_balance at_drishti=%g by_our_ledger=%g using=%g reserve=%g spendable=%g", provider, own,
                 self.balance, self.budget.reserve_floor, self.spendable())
        self.warn_spent()
        return self.balance

    def known_balance(self) -> float | None:
        return reserve.live_balance(self.con, self.balance, self.balance_row)

    def spendable(self) -> float:
        """Credits that can still be spent before the reserve floor (0 when the balance is unknown)."""
        now = self.known_balance()
        return 0.0 if now is None else max(now - self.budget.reserve_floor, 0.0)

    def warn_spent(self) -> list[float]:
        """A warning line when the grant spent has passed a warning level (200 and 250); the levels passed."""
        now = self.known_balance()
        if now is None:
            return []
        spent = settings.grant() - now
        passed = [w for w in settings.warn_levels() if spent >= w]
        if passed:
            log.warning("drishti_credit_warning spent=%g of_grant=%g warning_level=%g stops_at_balance=%g", spent,
                        settings.grant(), max(passed), self.budget.reserve_floor)
        return passed

    def close_balance(self) -> float:
        """After spending: read the balance again and write one reconcile row (the real debit next to the estimate).
        Returns the real debit of the run."""
        row = store.last_id(self.con)
        after = self.provider_balance("balance after spending")
        real = (self.opened_with if self.opened_with is not None else after) - after
        store.record(self.con, endpoint=USAGE, purpose="reconcile", module=self.module, request_id=uuid.uuid4().hex,
                     params=None, estimated=0.0, actual=real, outcome="reconciled", balance_before=self.opened_with,
                     balance_after=after, ticket=self.budget.ticket, at=self.clock())
        self.balance, self.balance_row = min(after, self._own_balance(row)), row
        self.warn_spent()
        return real
