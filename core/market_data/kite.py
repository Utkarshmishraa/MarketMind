"""Read-only Kite Connect client for the Insight data service (T-143).

Market-data GETs (/quote, /instruments/{exchange}, /instruments/historical, incl. continuous=1 futures day history)
and the account reads. The only POSTs are Kite CALCULATIONS (no order, nothing on the account changes), each sent from
the one calculation sender (market_data/kite_calculations.py, which replaces this client's GET for them) and named
in tests/ops/test_t2498_no_order_path.py (T-2509 / T-3393). No order, GTT or alert endpoint exists here.
Credentials are read from the server's Kite session file on every call (the server replaces it atomically on login),
never logged, never returned to callers.
"""
from __future__ import annotations

import asyncio
import contextvars
import csv
import gzip
import hashlib
import io
import json
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from shared.contracts.kite_session import (PRIMARY_ACCOUNT, book_account, logged_in_keys,
                                           read_session_credentials)

KITE_BASE = os.getenv("ZERODHA_API_BASE_URL", "https://api.kite.trade").rstrip("/")
QUOTE_BATCH = 400          # Kite allows up to 500 instruments per /quote call
QUOTE_CACHE_TTL = 1.5      # collapse Dashboard / Insight overlap at the shared quote budget (T-1104)
# Past this many held /quote bodies the ones older than QUOTE_CACHE_TTL are dropped (T-4076: named for the memory
# budget, memory_budget). UNCALIBRATED technical bound, no trading value.
QUOTE_CACHE_PRUNE_AT = 2_000
IST = timezone(timedelta(hours=5, minutes=30))
# T-1767 G3 #6 (audit root cause of the 6-12 s catalogue / members hang after a weekend restart): the instrument list
# belongs to a SESSION day, not a calendar day (``instrument_day``). While Kite cannot give a list (logged out, down)
# the newest list on disk is served, labelled with its day, and Kite is asked again at most once per this many seconds
# (technical bound, no trading value).
INSTRUMENTS_RETRY_S = 60.0
_INSTRUMENT_FILE = re.compile(r"^instruments-(?P<exchange>[A-Z]+)-(?P<day>\d{4}-\d{2}-\d{2})\.csv(?:\.gz)?$")
REJECTED_FILE = "kite_rejected_token.json"   # G3 #6: the rejection survives a restart (a one-way hash prefix only)
# Live 24 Oct (Saturday, Kite logged out): every market-data read still sent the rejected token to Kite - 338 calls in
# 34 min, each answered 403 after a 2-5 s wait for its limiter slot, so ~80 % of market-data's answers were slow 503s.
# A token Kite rejected (403 TokenException) is not sent again: the same token is answered TOKEN_EXPIRED at once, with
# no Kite call and no limiter slot. A new token (the server writes it on login) is tried at once; the same token is
# re-tried at most once per this many seconds (a rejected Kite token never becomes valid again; this only bounds a
# wrong reading).
REJECTED_TOKEN_RECHECK_S = float(os.getenv("KITE_REJECTED_TOKEN_RECHECK_SECONDS", "") or 300)
SESSION_EXPIRED = "Kite session expired: log in again from Settings"
# Live 26 Oct 2026 11:28-15:37 IST: 29 single Kite /quote calls answered HTTP 403 while the session was valid (the calls
# right before and after each answered 200 with the same token). Each was reported as SESSION_EXPIRED / TOKEN_EXPIRED, so
# 17 option-quotes and 5 quotes reads answered 503 + Retry-After "log in again" to decisions' liquidity check. Only a
# 403 TokenException is the session ("session expiry, invalidation", https://kite.trade/docs/connect/v3/exceptions/,
# read 2026-10-23); any other 403 (PermissionException, InputException, ...) is one request's refusal: REFUSED, an
# ordinary upstream error (HTTP 502) carrying Kite's error type and message. An unreadable 403 body stays TOKEN_EXPIRED.
REFUSED = "REFUSED"
# T-3391 (owner 12 Nov 2026 18:30): with two logged-in Kite keys a market-data read (quotes, history, instruments) goes
# on the key first in its lane's order (shared.contracts.kite_session.key_order: the book's key first, the bulk lane the
# tracked key first). That is fixed routing: the read stays on that key. Committee review 13 Nov 2026 (market data P1,
# action 10; the owner's decision D2 pending): the Kite Connect terms (https://kite.trade/terms, retrieved 2026-11-13)
# need Zerodha's written consent to use the APIs beyond their limits (2(b)) and treat a circumvention as a reason to end
# API access (2(a)), so a read NEVER moves to the other key because its own key is busy or answered HTTP 429 ("Too many
# requests", https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-11-12). On a 429 the key rests for the
# answer's Retry-After (else kite_limiter.RATE_LIMIT_COOL_S, at most 60 s) and the read fails labelled RATE_LIMITED.
# T-3441: the rest is the key's, kept in its shared slot file (kite_limiter.rest_after_429), so the server and every
# other process wait it out too, and a 429 any of them got rests this process's reads; a later read on a resting key
# waits for the rest when it ends within RATE_LIMIT_WAIT_MAX_S, else fails labelled at once with no Kite
# call. Only a key whose session ended (403 TokenException) hands its reads to another logged-in key. Account reads
# (profile, margins, portfolio) never move between keys: the book's key while it is logged in, else the one logged-in
# key (as before T-3391). ARCHITECT choices (spacing margins, not Kite rules).
# Owner decision D2 (14 Nov 2026, in chat, told the Kite docs do not say whether the limit is per API key or per account
# and told the terms clause above): "use both keys and make it 2x faster". The two keys are two separate Zerodha
# accounts (A and B), each its own Kite Connect app with its own documented "Historical candle 3req/second"
# (https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-11-14), so a key that spends only its own budget
# exceeds no limit. So BULK-lane history reads (/instruments/historical only) are spread round-robin across every
# logged-in key, each through its own limiter budget (kite_limiter ``<account>.historical``, unchanged): two keys = up to
# twice the bulk history rate, no key ever above its own target. Still: a read is never re-sent on another key after a
# 429; the key that answered 429 leaves the bulk rotation for kite_limits.yaml ``bulk_spread.bench_seconds_after_429``
# (logged once); a 403 TokenException hands the read on as before; one key logged in = exactly as before; urgent and
# normal reads keep the fixed routing above. ``bulk_spread.enabled`` (default on, owner) turns the spreading off.
# Owner decision 19 Nov 2026 (T-3857, "spread quotes across both Kite keys"), after the 17 Nov finding that Account B's key
# took every quote while A's quote budget sat idle: QUOTE reads (every lane) and urgent / normal HISTORY reads go on the
# logged-in key with the most free budget in their family (``_by_free_budget``), each key through its OWN family budget, so
# no key exceeds its own documented limit; a read answered 429 is sent ONCE more on the other key (never a storm: one
# retry, that key's own rest and budget apply, else the labelled RATE_LIMITED answer stands). This replaces the
# committee review's "never moves on 429" for these reads only (the owner's decision, with the per-key budgets above as the
# reason); account reads, bulk history (D2 above) and one-key machines keep the rules above. kite_limits.yaml ``read_spread``.
READ_SPREAD_FAMILIES = ("quote", "historical")
HISTORY_PATH = "/instruments/historical"
RATE_LIMIT_WAIT_MAX_S = 5.0
RATE_LIMITED = "RATE_LIMITED"
# T-3506: market-data's own queue for a Kite slot was full or waited past the caller lane's limit (kite_limits.yaml
# queue): the read is answered at once with this status (HTTP 503) and no slot was spent.
BUSY = "BUSY"

# T-1313: which core service asked. Each service's market-data client sends CALLER_HEADER; the app's middleware sets
# CALLER for the request, and every kite_market_request event and the candle cache counters carry it. A shared
# (coalesced) Kite call runs in the context of the request that started it.
CALLER_HEADER = "X-MarketMind-Caller"
CALLER: contextvars.ContextVar[str] = contextvars.ContextVar("marketmind_caller", default="unknown")
# T-1976: the limiter lane of a Kite call made for several callers at once (a shared quote batch takes the highest lane
# among its readers); None = the lane of CALLER (kite_limiter.lane_for).
LANE: contextvars.ContextVar[str | None] = contextvars.ContextVar("marketmind_kite_lane", default=None)
# T-1976: the read in progress's upstream call record (outcome, queue wait); a Kite call made for it adds its slot wait.
# A shared call (a coalesced history fetch, a quote batch) runs in the context of the read that started it.
UPSTREAM: contextvars.ContextVar[dict | None] = contextvars.ContextVar("marketmind_upstream_record", default=None)
# Owner decision D2: set by the history route, gets the account id (never a key or token) of every key whose Kite call
# backed the read; empty when held days answered it or it shared another read's call.
SERVED: contextvars.ContextVar[list | None] = contextvars.ContextVar("marketmind_kite_served", default=None)
# Owner review brief (Phase 4): set by the history route; gets the read's upstream record, so the answer (and an error
# answer) says what this read cost (``read_cost``). The record of a read that joined another's call shows no Kite call.
READ: contextvars.ContextVar[dict | None] = contextvars.ContextVar("marketmind_history_read", default=None)
# What the transport counts per history read and per caller, where each request is actually sent (``_note_http``):
# kite_calls = Kite HTTP requests sent (after the limiter's grant); http_429 = Kite answered "too many requests";
# refused = the bounded Kite queue refused the read before any request (full / waited too long: BUSY);
# resent = a request sent again on another key after its key's session ended (403 TokenException);
# no_answer = the request got no HTTP answer (network); http_errors = any other non-200 answer;
# empty = a 200 answer with no candles. Logical reads / cache outcomes are history_days' counters, never these.
HTTP_COUNTS = ("kite_calls", "http_429", "refused", "resent", "no_answer", "http_errors", "empty")


def read_cost(record: dict) -> dict:
    """What one history read cost, for its answer: the cache's outcome (hit, hit_closed, partial miss, coalesced,
    stream, miss, error; unknown when no cache decided it), ``kite_calls`` (Kite requests this read sent; 0 when held days answered it or it joined
    another read's call) and any other HTTP_COUNTS event. Counts only, no candle, token or account data."""
    return {"outcome": record.get("outcome", "unknown"), "partial": bool(record.get("partial")),
            "kite_calls": int(record.get("kite_calls", 0)),
            **{name: int(record[name]) for name in HTTP_COUNTS[1:] if record.get(name)}}
MAX_WAIT_CALLERS = 32          # distinct caller tags counted separately per family in queue_waits (the rest: "other")
_CALLER_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")


def load_bulk_spread(path: Path | None = None) -> dict:
    """Owner decision D2 (module note at RATE_LIMIT_WAIT_MAX_S): kite_limits.yaml ``bulk_spread``: ``enabled`` (true /
    false) and ``bench_seconds_after_429`` (a number in (0, 3600]). A missing or malformed block is an error."""
    import yaml
    import kite_limiter
    path = path or kite_limiter.LIMITS_FILE
    block = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("bulk_spread")
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise ValueError(f"{path}: bulk_spread needs enabled: true|false and bench_seconds_after_429")
    bench = block.get("bench_seconds_after_429")
    if isinstance(bench, bool) or not isinstance(bench, (int, float)) or not 0 < bench <= 3600:
        raise ValueError(f"{path}: bulk_spread.bench_seconds_after_429 must be a number in (0, 3600]")
    return {"enabled": block["enabled"], "bench_seconds_after_429": float(bench)}


def load_read_spread(path: Path | None = None) -> dict:
    """Owner decision 19 Nov 2026 (T-3857): kite_limits.yaml ``read_spread``: ``enabled`` (true / false), ``families``
    (a non-empty list of quote / historical) and ``sticky_slack_seconds`` (a number in [0, 60]). A missing or malformed
    block is an error."""
    import yaml
    import kite_limiter
    path = path or kite_limiter.LIMITS_FILE
    block = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("read_spread")
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise ValueError(f"{path}: read_spread needs enabled: true|false, families and sticky_slack_seconds")
    families = block.get("families")
    if (not isinstance(families, list) or not families
            or any(f not in READ_SPREAD_FAMILIES for f in families)):
        raise ValueError(f"{path}: read_spread.families must be a non-empty list of {', '.join(READ_SPREAD_FAMILIES)}")
    slack = block.get("sticky_slack_seconds")
    if isinstance(slack, bool) or not isinstance(slack, (int, float)) or not 0 <= slack <= 60:
        raise ValueError(f"{path}: read_spread.sticky_slack_seconds must be a number in [0, 60]")
    return {"enabled": block["enabled"], "families": tuple(families), "sticky_slack_seconds": float(slack)}


log = logging.getLogger(__name__)


def _newest_bar_age(candles: list) -> float | None:
    """Seconds from the newest candle's open (Kite's IST stamp) to now: the age of the newest data a read served."""
    if not candles:
        return None
    try:
        from market_data.history_days import bar_open, naive_ist
        return (naive_ist(datetime.now(IST)) - bar_open(candles[-1][0])).total_seconds()
    except (ValueError, TypeError, IndexError):
        return None


def _lane_of_caller() -> str:
    import kite_limiter
    return kite_limiter.lane_for(CALLER.get())


def caller_tag(value: str | None) -> str:
    """A header value as a caller tag: lower-case [a-z0-9._-], at most 40 chars; anything else is "unknown"."""
    tag = (value or "").strip().lower()
    return tag if _CALLER_RE.fullmatch(tag) else "unknown"


def instrument_day(now: datetime) -> date:
    """The session day whose Kite instrument list answers a read at ``now`` (shared.session.instrument_list_day, the one
    rule, shared with decisions' contract facts): today on a trading day once Kite has published the day's list, else
    the last session's (a Saturday, a holiday, a trading morning before the list exists). T-1950: before, the quiet-spell
    day, so 08:35-09:00 served the previous session's list while decisions wanted today's. A day the schedule cannot
    verify: today IST (as before)."""
    import shared.session
    day = shared.session.instrument_list_day(now)
    return day if day is not None else now.astimezone(IST).date()


def instrument_rows(text: str) -> list[dict]:
    """The rows of a Kite instrument list (CSV), the same dicts csv.DictReader gives, with equal values held once.
    T-4076 (measured with tracemalloc on Python 3.11, a 90,000-row synthetic NFO list: ~1,080 bytes a row, 97 MB): the
    exchange, segment, name, expiry, instrument type, tick and lot size, last price and most strikes repeat across rows,
    and each row held its own copy of every one; now one string per distinct value (~600 bytes a row). Readers get
    equal dicts (same keys, same values, same order); only the identity of equal strings is shared."""
    held: dict[str, str] = {}
    share = held.setdefault
    return [{name: share(value, value) if isinstance(value, str) else value for name, value in row.items()}
            for row in csv.DictReader(io.StringIO(text))]


def _read_dump(path: Path) -> str:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return fh.read()
    return path.read_text(encoding="utf-8")


def _error_type(response) -> str | None:
    """Kite's ``error_type`` of an error answer (TokenException, PermissionException, ...), None when unreadable."""
    try:
        body = response.json()
    except (ValueError, AttributeError, TypeError):
        return None
    return body.get("error_type") if isinstance(body, dict) else None


def _error_message(response) -> str:
    """Kite's ``message`` of an error answer, redacted and bounded."""
    try:
        body = response.json()
    except (ValueError, AttributeError, TypeError):
        return ""
    from shared.observability.redact import redact_text
    return redact_text(str(body.get("message") or ""), 160) if isinstance(body, dict) else ""


class KiteError(RuntimeError):
    def __init__(self, message: str, status: str = "ERROR", retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after      # RATE_LIMITED: seconds until the key's rest ends


class KiteClient:
    def __init__(self, cache_dir: Path, client: httpx.AsyncClient | None = None):
        self.cache_dir = cache_dir
        self.client = client or httpx.AsyncClient(timeout=15.0)
        # T-951: one queue per Kite endpoint family, not one for the whole process. With a single lock, a quote call
        # waiting ~1.25 s for its shared-limiter slot held every historical call behind it (15-16 Oct: historical
        # requests queued p50 2.6 s / p90 4.9 s while the historical budget was 35 % used; the orchestrator's 5 s
        # candle reads timed out). Kite's limits are per family; the shared limiter (kite_limiter) still spaces each.
        # T-1976: the per-family queue is ordered by lane (urgent, normal, bulk; kite_limiter.LaneGate), so capture
        # repair and open-position quotes go before bulk candle refreshes; the shared budget is unchanged.
        self._gates: dict = {}
        self.queue_granted: dict[str, int] = {}     # T-1520: Kite calls granted per endpoint class since start
        # T-1976: per family, per caller: lane, calls, total and longest wait for the slot (in-process queue + shared
        # limiter), on /health -> kite_queue_waits; every kite_market_request event carries its own queue_wait_ms
        self.queue_waits: dict[str, dict[str, dict]] = {}
        # T-3506: per family, the reads refused by the bounded queue (full / waited past the lane's limit), on /health
        self.queue_refused: dict[str, dict[str, int]] = {}
        # Owner review brief (Phase 4): per caller, the Kite HISTORY requests actually sent and how Kite answered them
        # (HTTP_COUNTS), the transport's own count; on /health beside each caller's history cache row (``kite_http``)
        self.history_http: dict[str, dict[str, int]] = {}
        self._quote_lock = asyncio.Lock()
        self._quote_cache: dict[str, tuple[float, dict]] = {}
        # T-1716: the quote batch in flight or queued per instrument, and the batch still collecting names behind it
        self._quote_batch_of: dict[str, asyncio.Future] = {}
        self._quote_next: tuple[asyncio.Future, list[str]] | None = None
        # T-1734: strong references to the running batch runners (the event loop keeps only a weak one; an unreferenced
        # task can be garbage-collected mid-call and leave its readers waiting), like chain._refresh_tasks
        self._quote_runners: set[asyncio.Task] = set()
        self.quote_batches = {"reads": 0, "batches": 0, "kite_calls": 0, "joined": 0}   # /health: how quotes were met
        # exchange -> (session day the list answers for, rows, day of the list served); the two days differ only while
        # the newest list on disk is served because Kite could not give the session day's list (G3 #6)
        self._instruments: dict[str, tuple[str, list[dict], str]] = {}
        self._instrument_locks: dict[str, asyncio.Lock] = {}   # one load per exchange at a time (single flight)
        self._instruments_retry_at: dict[str, float] = {}      # exchange -> monotonic time Kite is asked again
        self.instruments_list: dict[str, dict] = {}            # exchange -> {"day", "fallback_reason"}: served label
        self._master = None                 # DF-1 versioned instrument master (created on first complete list)
        self.master_error: str | None = None
        # T-2236: exchange -> when the served list was fetched from Kite (ISO IST). One value per exchange: before, one
        # field for all, so a BSE / BFO / NSE list loaded later (09:44 on 29 Oct) was reported as the NFO list's time
        self.instruments_fetched_at: dict[str, str] = {}
        self.last_error: str | None = None
        self.last_ok_at: float | None = None
        # token fingerprint -> monotonic time Kite rejected it (T-3391: one per key; a rejected key never blocks another)
        self._rejected: dict[str, float] = self._load_rejected()
        self.rejected_skips = 0                           # reads answered TOKEN_EXPIRED without calling Kite
        # T-3858: token fingerprint -> monotonic time its ONE re-try after the recheck window was picked (_pick)
        self._rechecks: dict[str, float] = {}
        # T-3391: Kite calls per account key, the reads that moved to another key because their key's session ended
        # (committee review 13 Nov 2026: the only move left)
        self.calls_by_account: dict[str, int] = {}
        self.spills = {"session_ended": 0}
        # T-3408: per account key, the reads that moved AWAY from it (its session ended) and every 429 it got
        self.spills_by_account: dict[str, dict[str, int]] = {}
        self.rate_limited_by_account: dict[str, int] = {}
        self.last_account: str | None = None
        # owner decision D2: bulk history reads round-robin across the logged-in keys; account -> monotonic time a key
        # benched after a 429 rejoins the rotation; per account, the bulk history reads it was handed
        self.bulk_spread = load_bulk_spread()
        self._bulk_turn = 0
        self._bulk_benched: dict[str, float] = {}
        self.bulk_spread_by_account: dict[str, int] = {}
        # owner decision 19 Nov 2026 (T-3857): quote and urgent / normal history reads go on the key with the most free
        # budget; per account, the reads placed on it by that choice and the reads it took over after the other key's 429
        self.read_spread = load_read_spread()
        self._spread_turn = 0
        self._waiting: dict[tuple[str, str], int] = {}      # (account, family) -> reads of this process waiting for a slot
        self._affinity: dict[str, str] = {}                  # instrument token -> the key its candle reads stay on
        self.read_spread_by_account: dict[str, int] = {}
        self.took_over_by_account: dict[str, int] = {}
        from market_data.history_days import HistoryDays
        # T-1520: history held by (token, interval, day): completed days kept on disk, today's completed bars only,
        # one Kite call per missing range, identical misses in flight share it.
        self.candle_cache = HistoryDays(cache_dir / "history_days.sqlite3")
        # T-2273: today's missing bars from the collector's stream before a Kite call (market_data.stream_tail); set by
        # the service app when SIGNAL_ENGINE_URL names the collector, None otherwise (Kite only, as before)
        self.stream_tail = None
        # Optional, deliberately metadata-only observers installed by the service app: one per Kite call
        # (request_observer) and, T-1976, one per historical / quote read (upstream_observer: caller, key, cache
        # outcome, queue wait, data age).
        self.request_observer = None
        self.upstream_observer = None

    def _observe_request(self, family: str, status: int, duration_ms: float, error_type: str | None = None,
                         queued: tuple[str, float] | None = None) -> None:
        observer = self.request_observer
        if observer is None:
            return
        extra = {"error_type": error_type} if error_type else {}   # 26 Oct: which Kite refusal an error answer was
        if queued:                                                  # T-1976: the lane and the wait for the slot
            extra.update(lane=queued[0], queue_wait_ms=round(queued[1], 1))
        try:
            observer(family=family, status=status, duration_ms=round(duration_ms, 2), caller=CALLER.get(), **extra)
        except Exception:
            # Telemetry must never make a read-only market-data request fail.
            pass

    def _note_http(self, family: str, name: str) -> None:
        """One transport event of a history request (HTTP_COUNTS), for the caller and the read in progress (UPSTREAM:
        a coalesced reader's own record never gets the call it joined). Other endpoint families are not counted here."""
        if family != "historical":
            return
        rows = self.history_http
        caller = CALLER.get()
        if caller not in rows and len(rows) >= MAX_WAIT_CALLERS:
            caller = "other"
        row = rows.setdefault(caller, dict.fromkeys(HTTP_COUNTS, 0))
        row[name] += 1
        if (record := UPSTREAM.get()) is not None:
            record[name] = record.get(name, 0) + 1

    def _count_wait(self, family: str, lane: str, wait_ms: float) -> None:
        rows = self.queue_waits.setdefault(family, {})
        caller = CALLER.get()
        if caller not in rows and len(rows) >= MAX_WAIT_CALLERS:
            caller = "other"
        row = rows.setdefault(caller, {"lane": lane, "calls": 0, "wait_ms_total": 0.0, "wait_ms_max": 0.0})
        row["lane"], row["calls"] = lane, row["calls"] + 1
        row["wait_ms_total"] = round(row["wait_ms_total"] + wait_ms, 1)
        row["wait_ms_max"] = round(max(row["wait_ms_max"], wait_ms), 1)

    def _observe_upstream(self, family: str, key: str, record: dict, started: float, data_age_s: float | None) -> None:
        """T-1976 (architecture review 26 Oct, B section 5 P2 / A-12): one record per market-data read that Kite backs:
        who asked (caller), what (key), how it was met (outcome: hit, coalesced, miss; quotes also joined / partial),
        the wait for a Kite slot this read paid (queue_wait_ms), how old the newest data served is (data_age_s), and
        the read's own duration. Metadata only (no prices, no account data). Never raises."""
        observer = self.upstream_observer
        if observer is None:
            return
        try:
            observer(caller=CALLER.get(), family=family, key=key, outcome=record.get("outcome", "error"),
                     queue_wait_ms=round(record.get("queue_wait_ms", 0.0), 1),
                     data_age_s=None if data_age_s is None else round(data_age_s, 1),
                     duration_ms=round((time.perf_counter() - started) * 1000, 1))
        except Exception:
            pass        # telemetry must never fail a read-only market-data request

    def _is_rejected(self, fingerprint: str) -> bool:
        at = self._rejected.get(fingerprint)
        return at is not None and time.monotonic() - at < REJECTED_TOKEN_RECHECK_S

    def _skip_rejected(self, fingerprint: str) -> None:
        """TOKEN_EXPIRED at once, with no Kite call, for the token Kite rejected within REJECTED_TOKEN_RECHECK_S."""
        if self._is_rejected(fingerprint):
            self.rejected_skips += 1
            self.last_error = SESSION_EXPIRED
            raise KiteError(SESSION_EXPIRED, "TOKEN_EXPIRED")

    def _load_rejected(self) -> dict[str, float]:
        """G3 #6: the rejections written before a restart, while still inside their recheck window (else none). T-3391:
        one row per rejected key; the one-row file of before reads too."""
        try:
            body = json.loads((self.cache_dir / REJECTED_FILE).read_text(encoding="utf-8"))
            rows = body.get("rejected") if isinstance(body.get("rejected"), list) else [body]
        except (OSError, ValueError, TypeError, AttributeError):
            return {}
        kept = {}
        for row in rows:
            try:
                fingerprint, age = str(row["fingerprint"]), time.time() - float(row["rejected_at"])
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= age < REJECTED_TOKEN_RECHECK_S:
                kept[fingerprint] = time.monotonic() - age
        return kept

    def _set_rejected(self, fingerprint: str, rejected: bool) -> None:
        """Remember (or forget, after a successful call) one rejected token's fingerprint, in memory and on disk. A disk
        failure keeps the memory copy (the file only carries the rejection over a restart) and is put on last_error."""
        if rejected:
            self._rejected[fingerprint] = time.monotonic()
        elif self._rejected.pop(fingerprint, None) is None:
            return
        path = self.cache_dir / REJECTED_FILE
        try:
            if not self._rejected:
                path.unlink(missing_ok=True)
            else:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                rows = [{"fingerprint": f, "rejected_at": time.time() - (time.monotonic() - at)}
                        for f, at in self._rejected.items()]
                path.write_text(json.dumps({"rejected": rows}), encoding="utf-8")
        except OSError as exc:
            self.last_error = self.last_error or f"Kite rejection not stored: {type(exc).__name__}"

    def _keys(self, path: str, family: str, lane: str, account: str | None = None) -> list[tuple[str, str, str]]:
        """T-3391: the logged-in keys this read may use, in its lane's order. Account reads (profile, margins, the margin
        calculation, the permission probe) go on ONE key and never move: the book's while it is logged in, else the
        one logged-in key (owner 12 Nov 2026: with B not logged in everything runs on A exactly as before).
        T-3396: ``account`` pins the read to that account's own key and budget (one account's holdings or auctions),
        never another account's key; that account not logged in = no key (the caller's "not logged in" answer)."""
        keys = logged_in_keys(lane, reader=read_session_credentials)
        if account is not None:
            return [k for k in keys if k[0] == account]
        if family == "other" and not path.startswith("/instruments"):
            book = book_account().id
            keys = [k for k in keys if k[0] == book] or keys[:1]
        return keys

    @staticmethod
    def _gate_key(family: str, account: str) -> str:
        return family if account == PRIMARY_ACCOUNT else f"{account}.{family}"

    def _pick(self, keys: list[tuple[str, str, str]]) -> tuple[str, str, str, str]:
        """T-3391: (account, api_key, token, fingerprint) of the key this read goes on: the first in its lane's order
        whose token Kite has not rejected. Never another key because this one is busy or resting (module note at
        RATE_LIMIT_WAIT_MAX_S)."""
        rows = [(a, k, t, hashlib.sha256(t.encode()).hexdigest()[:16]) for a, k, t in keys]   # one-way, never logged
        live = [r for r in rows if not self._is_rejected(r[3]) and not self._recheck_running(r[3])]
        if not live:                                 # every key rejected: TOKEN_EXPIRED at once, no Kite call
            self.rejected_skips += 1
            self.last_error = SESSION_EXPIRED
            raise KiteError(SESSION_EXPIRED, "TOKEN_EXPIRED")
        if live[0][3] in self._rejected:
            # T-3858 (live 17 Nov 04:38-06:59, Kite logged out: each strategy-workbench rebuild sent 6-7 charges
            # calculations at once, and once the recheck window had passed every one of them reached Kite with the dead
            # token): this read is the rejected token's ONE re-try; until it is answered (``_send``) every other read
            # of this key keeps the at-once answer.
            self._rechecks[live[0][3]] = time.monotonic()
        return live[0]

    def _recheck_running(self, fingerprint: str) -> bool:
        """T-3858: True while the one re-try of a rejected token (after REJECTED_TOKEN_RECHECK_S) is on its way to Kite."""
        at = self._rechecks.get(fingerprint)
        return at is not None and time.monotonic() - at < REJECTED_TOKEN_RECHECK_S

    async def _rest(self, family: str, account: str) -> None:
        """A key resting after a 429 (module note at RATE_LIMIT_WAIT_MAX_S): wait for a short rest, else fail labelled
        at once without a Kite call. The read is never sent on another key instead. T-3441: the rest is the key's shared
        slot (kite_limiter.rest_left), whichever process got the 429; a wait within one slot's spacing is the limiter's
        ordinary turn, not a rest."""
        import kite_limiter
        left = kite_limiter.rest_left(family, None if account == PRIMARY_ACCOUNT else account)
        if left <= kite_limiter.interval(family):
            return
        if left > RATE_LIMIT_WAIT_MAX_S:
            self.last_error = f"Kite rate limit: this key rests {left:.0f} s after HTTP 429"
            raise KiteError(f"{self.last_error}; the read is not moved to another key", RATE_LIMITED, retry_after=left)
        await asyncio.sleep(left)

    def _count_spill(self, account: str) -> None:
        self.spills["session_ended"] += 1
        row = self.spills_by_account.setdefault(account, {"session_ended": 0})
        row["session_ended"] += 1
        self._note("moved_away", account)

    @staticmethod
    def _rest_key(family: str, account: str, response) -> None:
        """T-3441: the key that answered 429 rests in its shared slot file (kite_limiter.rest_after_429)."""
        import kite_limiter
        try:
            kite_limiter.rest_after_429(family, response, None if account == PRIMARY_ACCOUNT else account)
        except Exception:   # noqa: BLE001 - the rest must never turn the labelled RATE_LIMITED answer into a crash
            pass

    @staticmethod
    def _note(kind: str, account: str) -> None:
        """T-3408: the shared per-key count (kite_limiter.note_event), read by the System line of every key."""
        import kite_limiter
        try:
            kite_limiter.note_event(kind, None if account == PRIMARY_ACCOUNT else account)
        except Exception:   # noqa: BLE001 - counting must never fail a read
            pass

    async def _send(self, path: str, params=None, *, send=None, account: str | None = None) -> tuple[httpx.Response, str]:
        """One Kite GET through this process's queue for its endpoint class and the shared limiter; the response and
        the token fingerprint. Raises KiteError when not logged in, the token was just rejected, or no answer came.
        T-2518: ``send(client, url, headers)`` replaces the GET for the approved Kite calculations only
        (market_data/kite_calculations.py, the approved calculations; guard tests/ops/test_t2498_no_order_path.py)."""
        import kite_limiter     # T-374: shared per-key budget by endpoint family (limits: core/config/kite_limits.yaml)
        family = kite_limiter.family_for_path(path)
        lane = LANE.get() or kite_limiter.lane_for(CALLER.get())
        keys = self._keys(path, family, lane, account)   # T-3391: whichever key is logged in (one account: the primary)
        if not keys:
            raise KiteError("Kite is not logged in (log in from Settings)" if account is None
                            else "This Kite account is not logged in (log in from Settings)", "UNCONFIGURED")
        spread = (account is None and lane == "bulk" and family == "historical" and send is None
                  and self.bulk_spread["enabled"] and len(keys) > 1)
        if spread:
            keys = self._bulk_rotation(keys)
        # owner decision 19 Nov 2026 (T-3857): the key with the most free budget in the family; one retry after a 429
        placed = (not spread and account is None and send is None and len(keys) > 1 and self.read_spread["enabled"]
                  and family in self.read_spread["families"] and (family == "quote" or path.startswith(HISTORY_PATH)))
        if placed:
            keys = self._by_free_budget(keys, family, path)
        first_429: tuple[httpx.Response, str] | None = None
        while True:
            try:
                account, api_key, token, fingerprint = self._pick(keys)
            except KiteError:
                if first_429 is not None:               # the one retry has no usable key: the first answer stands
                    return first_429
                raise
            slot = (account, family)
            others = [k for k in keys if k[0] != account]
            moved = False
            self._waiting[slot] = self._waiting.get(slot, 0) + 1
            try:
                try:
                    await self._rest(family, account)
                    r = await self._send_on(account, api_key, token, fingerprint, path, params, family, lane, send)
                except KiteError as exc:
                    if first_429 is not None:
                        return first_429                # the retry could not be sent (resting key, busy queue): RATE_LIMITED
                    if exc.status == "TOKEN_EXPIRED" and others and self._is_rejected(fingerprint):
                        moved = True                    # T-4160: this key's token was rejected while the read queued
                    else:
                        raise
            finally:
                self._waiting[slot] -= 1
                # T-3858: a re-try of a rejected token is over (answered or not): its answer says what the token is
                # now (a 403 TokenException starts a new window below or in _answer; a 200 forgets the rejection)
                self._rechecks.pop(fingerprint, None)
            if moved:
                # T-4160 (19 Nov accounts batch): a read that waited for its slot behind the call that got the 403 was
                # answered TOKEN_EXPIRED by the at-once skip (G3 #6) though the other logged-in key could read it; it is
                # handed on exactly as the read that met the 403 is (below): one key, the other key reads it
                self._count_spill(account)
                self._note_http(family, "resent")
                keys = others
                continue
            if r.status_code == 429:                     # T-3408: every 429 counted on its key
                self._note_http(family, "http_429")
                self.rate_limited_by_account[account] = self.rate_limited_by_account.get(account, 0) + 1
                self._note("http_429", account)
                if spread:
                    self._bench(account)
                # committee review 13 Nov 2026: the key rests; the read is answered RATE_LIMITED, never re-sent elsewhere
                # (except the spread reads below, owner decision 19 Nov 2026).
                # T-3441: the rest goes in the key's shared slot, so every process waits it out on this key
                self._rest_key(family, account, r)
                if placed and first_429 is None and others:
                    # owner decision 19 Nov 2026 (T-3857): ONE retry on the other key, through its own budget and rest
                    first_429 = (r, fingerprint)
                    keys = others
                    self.took_over_by_account[others[0][0]] = self.took_over_by_account.get(others[0][0], 0) + 1
                    self._note_http(family, "resent")
                    continue
                return r, fingerprint
            if r.status_code == 403 and _error_type(r) == "TokenException" and others:
                self._set_rejected(fingerprint, True)    # T-3391: this key's session ended; the other key reads it
                self._count_spill(account)
                self._note_http(family, "resent")
                keys = others
                continue
            return r, fingerprint

    def _by_free_budget(self, keys: list[tuple[str, str, str]], family: str, path: str) -> list[tuple[str, str, str]]:
        """Owner decision 19 Nov 2026 (T-3857): ``keys`` with the key that has the most free budget in ``family`` first,
        the rest after it by the same measure. A key's queue is the seconds until its next free slot in the shared limiter
        (``kite_limiter.rest_left``: every process's grants and any 429 rest) plus this process's reads still waiting for a
        slot, one slot's spacing each. The smallest queue wins; keys level (both idle) take turns, the lane's own order
        first. A candle read keeps its instrument on one key (``_affinity``) unless that key's queue is longer than the
        best one's by more than ``sticky_slack_seconds``; a quote is a stateless snapshot and has no affinity. A key whose
        token Kite rejected is left to ``_pick`` (it skips it)."""
        import kite_limiter
        keys = [k for k in keys if not self._is_rejected(hashlib.sha256(k[2].encode()).hexdigest()[:16])] or keys
        step = kite_limiter.interval(family)
        queue = {k[0]: kite_limiter.rest_left(family, None if k[0] == PRIMARY_ACCOUNT else k[0])
                 + self._waiting.get((k[0], family), 0) * step for k in keys}
        best = min(queue.values())
        level = [k for k in keys if queue[k[0]] - best < 1e-3]
        subject = path.split("/")[3] if family == "historical" and path.count("/") >= 3 else None
        chosen = level[self._spread_turn % len(level)]
        self._spread_turn += 1
        kept = self._affinity.get(subject) if subject else None
        if kept in queue and queue[kept] - best <= self.read_spread["sticky_slack_seconds"]:
            chosen = next(k for k in keys if k[0] == kept)
        if subject:
            if len(self._affinity) > QUOTE_CACHE_PRUNE_AT:   # the same bound as the quote cache's (a universe of symbols)
                self._affinity.clear()                   # a bound on memory; a placement is only a preference
            self._affinity[subject] = chosen[0]
        self.read_spread_by_account[chosen[0]] = self.read_spread_by_account.get(chosen[0], 0) + 1
        return [chosen] + sorted((k for k in keys if k is not chosen), key=lambda k: queue[k[0]])

    def _bulk_rotation(self, keys: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
        """Owner decision D2: the keys of one bulk history read, the next key in the round-robin first. A key benched
        after a 429 is left out of the turn (kept last, for the 403 hand-on only); every key benched = the lane's order
        (today's routing: the first key rests or fails labelled)."""
        now = time.monotonic()
        for account in [a for a, until in self._bulk_benched.items() if until <= now]:
            del self._bulk_benched[account]
            log.info("kite_bulk_spread key=%s rejoins the bulk history rotation", account)
        active = [k for k in keys if k[0] not in self._bulk_benched]
        if not active:
            return keys
        turn = self._bulk_turn % len(active)
        self._bulk_turn += 1
        first = active[turn][0]
        self.bulk_spread_by_account[first] = self.bulk_spread_by_account.get(first, 0) + 1
        return active[turn:] + active[:turn] + [k for k in keys if k not in active]

    def _bench(self, account: str) -> None:
        """Owner decision D2: a key that answered 429 leaves the bulk history rotation for the configured cool-down;
        logged once per bench (a further 429 while benched only extends it)."""
        if account not in self._bulk_benched:
            log.warning("kite_bulk_spread key=%s answered HTTP 429: out of the bulk history rotation for %.0f s",
                        account, self.bulk_spread["bench_seconds_after_429"])
        self._bulk_benched[account] = time.monotonic() + self.bulk_spread["bench_seconds_after_429"]

    async def _send_on(self, account: str, api_key: str, token: str, fingerprint: str, path: str, params, family: str,
                       lane: str, send) -> httpx.Response:
        """One Kite GET on one account's key: that key's queue (by lane) and shared budget, then the call."""
        import kite_limiter
        # T-1520: one queue per endpoint class; the queue covers the slot grant only. Spacing is the shared limiter's
        # alone (the per-process MIN_INTERVAL second limiter is gone), and the HTTP call runs after the grant, so a slow
        # Kite answer no longer stretches the spacing of the calls queued behind it. T-1976: the queue is ordered by
        # lane, and the wait for the slot is measured per caller. T-3391: one queue and budget per account key.
        # T-3506: the whole wait for the slot (this queue, then the shared spacing) is bounded by the lane's
        # max_wait_seconds (kite_limits.yaml queue); then the HTTP call has the client's own timeout. Past the bound, or
        # with the queue full, the read is answered BUSY at once and spends no slot.
        asked = time.perf_counter()
        limit = kite_limiter.max_wait(lane)
        try:
            async with self._gates.setdefault(self._gate_key(family, account), kite_limiter.LaneGate()).slot(lane, limit):
                # T-3507: the lane also orders this caller against every other process's waiters for the shared slot
                left = max(0.0, limit - (time.perf_counter() - asked))
                with kite_limiter.wait_limit(left), kite_limiter.in_lane(lane):
                    await (kite_limiter.acquire(family) if account == PRIMARY_ACCOUNT
                           else kite_limiter.acquire(family, account=account))
                self.queue_granted[family] = self.queue_granted.get(family, 0) + 1
                self.calls_by_account[account] = self.calls_by_account.get(account, 0) + 1
                self.last_account = account
                # G3 #6: a read queued behind the call that got the 403 is answered at once, not sent with the same token
                self._skip_rejected(fingerprint)
        except (kite_limiter.KiteQueueFull, kite_limiter.KiteQueueTimeout) as exc:
            kind = "full" if isinstance(exc, kite_limiter.KiteQueueFull) else "timed_out"
            row = self.queue_refused.setdefault(family, {"full": 0, "timed_out": 0})
            row[kind] += 1
            self._note_http(family, "refused")
            self._count_wait(family, lane, (time.perf_counter() - asked) * 1000)
            self.last_error = f"Kite queue busy ({family}, {lane} lane): {exc}"
            raise KiteError(self.last_error, BUSY) from exc
        started = time.perf_counter()
        queued = (lane, (started - asked) * 1000)
        self._count_wait(family, *queued)
        if (record := UPSTREAM.get()) is not None:
            record["queue_wait_ms"] = record.get("queue_wait_ms", 0.0) + queued[1]
        if (served := SERVED.get()) is not None:
            served.append(account)          # owner decision D2: which key served the read (an id, never a key)
        url, headers = f"{KITE_BASE}{path}", {"X-Kite-Version": "3", "Authorization": f"token {api_key}:{token}"}
        self._note_http(family, "kite_calls")       # the request is sent now: the one count of Kite history calls
        try:
            r = await (self.client.get(url, params=params, headers=headers) if send is None
                       else send(self.client, url, headers))
        except httpx.HTTPError as exc:
            self._note_http(family, "no_answer")
            self._observe_request(family, 0, (time.perf_counter() - started) * 1000, queued=queued)
            self.last_error = f"Kite request failed: {type(exc).__name__}"
            raise KiteError(self.last_error, "DISCONNECTED") from exc
        self._observe_request(family, r.status_code, (time.perf_counter() - started) * 1000,
                              _error_type(r) if r.status_code != 200 else None, queued=queued)
        if r.status_code not in (200, 429):         # 429 is counted once, by _send
            self._note_http(family, "http_errors")
        return r

    async def _get(self, path: str, params=None, *, raw: bool = False, account: str | None = None):
        return self._answer(*await (self._send(path, params) if account is None
                                    else self._send(path, params, account=account)), raw=raw)

    def _answer(self, r: httpx.Response, fingerprint: str, *, raw: bool = False):
        """Kite's answer to one call: its ``data``, or KiteError with the status (the session, a refusal, an error)."""
        if r.status_code == 403:
            kind = _error_type(r)
            if kind not in (None, "TokenException"):   # one request's refusal, not the session (see REFUSED)
                self.last_error = f"Kite refused the request (HTTP 403 {kind}: {_error_message(r)})"
                raise KiteError(self.last_error, REFUSED)
            self.last_error = SESSION_EXPIRED
            if kind == "TokenException":   # the token itself
                self._set_rejected(fingerprint, True)
            raise KiteError(self.last_error, "TOKEN_EXPIRED")
        if r.status_code == 429:
            import kite_limiter
            rest = kite_limiter.rest_seconds(r)
            self.last_error = f"Kite rate limit: this key rests {rest:.0f} s after HTTP 429"
            raise KiteError(f"{self.last_error}; the read is not moved to another key", RATE_LIMITED, retry_after=rest)
        if r.status_code != 200:
            self.last_error = f"Kite returned HTTP {r.status_code}"
            raise KiteError(self.last_error)
        self.last_error, self.last_ok_at = None, time.time()
        self._set_rejected(fingerprint, False)
        if raw:
            return r.text
        # T-2494: a 200 whose body is not a JSON object (a cut-off body, an HTML error page from a proxy) used to escape
        # as ValueError / AttributeError past every caller that handles KiteError, e.g. it ended the Recorder's whole
        # minute pass. It is Kite's failure to answer, reported like any other.
        try:
            body = r.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self.last_error = "Kite returned an unreadable response"
            raise KiteError(self.last_error)
        if body.get("status") != "success":
            raise KiteError("Kite response was not successful")
        return body.get("data")

    async def probe(self, path: str, params=None) -> dict:
        """T-1554: the user-run permission probe of one endpoint through the gateway queues: HTTP status, Kite error
        type and message as Kite answered them (a 403 is an answer here, not an error). Read-only GETs only."""
        row = {"ok": False, "httpStatus": None, "errorType": "", "message": ""}
        try:
            r, _ = await self._send(path, params)
        except KiteError as exc:
            return {**row, "message": str(exc)}
        try:
            body = r.json() if r.text else {}
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        ok = r.status_code == 200 and body.get("status") == "success"
        return {**row, "ok": ok, "httpStatus": int(r.status_code),
                "errorType": "" if ok else str(body.get("error_type", "")), "message": "" if ok else str(body.get("message", ""))}

    async def quote(self, instruments: list[str]) -> dict[str, dict]:
        """Kite /quote bodies for ``instruments``: fresh cached bodies (QUOTE_CACHE_TTL, successful values only) at once,
        the rest from ONE shared batch. T-1716 (live 22-23 Oct: market-data /quotes p50 2.5-3.7 s in session): every
        quote reader (the index list, both option chains, option quotes, /quotes) used to wait for the lock and then make
        its own Kite call, so N concurrent readers paid N limiter slots one after another. Now a name already being
        fetched joins that call, and every name asked while a call runs is collected into the NEXT batch: one /quote
        call (QUOTE_BATCH names each) for all of them once the running one ends. Fewer Kite calls, never more; a caller
        that goes away does not cancel a batch others wait for; a failed batch raises its error to each of its readers
        and is not stored (the next read asks again)."""
        record, started = {}, time.perf_counter()
        token = UPSTREAM.set(record)
        try:
            out = await self._quote(instruments, record)
        except BaseException:
            record["outcome"] = "error"
            raise
        finally:
            UPSTREAM.reset(token)
            names, ages = list(dict.fromkeys(instruments)), record.get("ages")
            key = f"quote:{names[0] if names else ''}" + (f"+{len(names) - 1}" if len(names) > 1 else "")
            self._observe_upstream("quote", key, record, started, max(ages) if ages else None)
        return out

    async def _quote(self, instruments: list[str], record: dict) -> dict[str, dict]:
        loop = asyncio.get_running_loop()
        requested = list(dict.fromkeys(instruments))
        now = time.monotonic()
        out: dict[str, dict] = {}
        ages: list[float] = record.setdefault("ages", [])
        for symbol in requested:
            entry = self._quote_cache.get(symbol)
            if entry is not None and now - entry[0] < QUOTE_CACHE_TTL:
                out[symbol] = entry[1]
                ages.append(now - entry[0])          # T-1976: how long ago Kite gave this answer
        missing = [symbol for symbol in requested if symbol not in out]
        self.quote_batches["reads"] += 1
        record["outcome"] = "hit"
        if not missing:
            return out
        batches: dict[int, asyncio.Future] = {}
        started = 0
        for symbol in missing:
            batch = self._quote_batch_of.get(symbol)
            if batch is None or batch.done() or batch.get_loop() is not loop:
                batch = self._queued_quote_batch(loop, symbol)
                started += 1
            else:
                self.quote_batches["joined"] += 1
            batches[id(batch)] = batch
        record["outcome"] = "partial" if out else "joined" if not started else "miss"
        for batch in batches.values():
            fetched = await asyncio.shield(batch)
            out.update({symbol: fetched[symbol] for symbol in missing if symbol in fetched})
        ages.extend(0.0 for symbol in missing if symbol in out)
        return out

    def _queued_quote_batch(self, loop, symbol: str) -> asyncio.Future:
        """The batch still collecting names (created, with its runner, when none is); ``symbol`` joins it."""
        queued = self._quote_next
        if queued is None or queued[0].done() or queued[0].get_loop() is not loop:
            future = loop.create_future()
            future.add_done_callback(lambda f: f.cancelled() or f.exception())   # never an unretrieved exception
            queued = self._quote_next = (future, [], [])
            runner = loop.create_task(self._run_quote_batch(future, queued[1], queued[2]))
            self._quote_runners.add(runner)
            runner.add_done_callback(self._quote_runners.discard)
        queued[1].append(symbol)
        queued[2].append(LANE.get() or _lane_of_caller())
        self._quote_batch_of[symbol] = queued[0]
        return queued[0]

    async def _run_quote_batch(self, future: asyncio.Future, names: list[str], lanes: list[str]) -> None:
        """One batch: waits for the batch before it, closes the name list (later names start the next batch), then one
        Kite /quote call per QUOTE_BATCH names; the bodies are cached and handed to every reader of the batch. T-1976:
        the batch queues for its slot in the highest lane among its readers (an open-position quote that joined a bulk
        reader's batch is not held back by it)."""
        try:
            async with self._quote_lock:
                if self._quote_next is not None and self._quote_next[0] is future:
                    self._quote_next = None           # names asked from here on go to the next batch
                import kite_limiter
                LANE.set(min(lanes or [kite_limiter.DEFAULT_LANE], key=kite_limiter.LANES.index))
                self.quote_batches["batches"] += 1
                fetched: dict[str, dict] = {}
                for start in range(0, len(names), QUOTE_BATCH):
                    self.quote_batches["kite_calls"] += 1
                    batch = names[start:start + QUOTE_BATCH]
                    fetched.update(await self._get("/quote", params=[("i", i) for i in batch]) or {})
                stored_at = time.monotonic()
                for symbol, value in fetched.items():
                    self._quote_cache[symbol] = (stored_at, value)
                # Bound memory if callers ask for a changing universe of symbols.
                if len(self._quote_cache) > QUOTE_CACHE_PRUNE_AT:
                    self._quote_cache = {symbol: entry for symbol, entry in self._quote_cache.items()
                                         if stored_at - entry[0] < QUOTE_CACHE_TTL}
        except BaseException as exc:   # noqa: BLE001 - handed to every reader of this batch, never stored
            if not future.done():
                future.set_exception(exc if isinstance(exc, Exception) else KiteError("Kite quote batch cancelled"))
            if not isinstance(exc, Exception):
                raise
        else:
            future.set_result(fetched)
        finally:
            for symbol in names:
                if self._quote_batch_of.get(symbol) is future:
                    del self._quote_batch_of[symbol]

    async def instruments(self, exchange: str = "NFO") -> list[dict]:
        """Kite instrument master (lots, strikes, expiries) - the source of truth for contract facts (R-068).
        G3 #6 (T-1767): the list of a SESSION day (``instrument_day``): a weekend, a holiday or a morning before the
        pre-open keeps the last session's list (before: a calendar-day key, so a Saturday never had "today's" file and
        every restart asked Kite, 6-12 s or a 503 when logged out). One load per exchange at a time; readers that
        arrive meanwhile get its answer. When Kite cannot give the day's list the newest list on disk is served and
        labelled with its day (``instruments_list``), and Kite is asked again after INSTRUMENTS_RETRY_S; with no list
        held or on disk Kite's error is raised."""
        now = datetime.now(IST)
        day = instrument_day(now).isoformat()
        cached = self._instruments.get(exchange)
        if cached and cached[0] == day and (cached[2] == day or not self._instrument_retry_due(exchange)):
            return cached[1]
        async with self._instrument_locks.setdefault(exchange, asyncio.Lock()):
            cached = self._instruments.get(exchange)
            if cached and cached[0] == day and (cached[2] == day or not self._instrument_retry_due(exchange)):
                return cached[1]
            final = self.cache_dir / f"instruments-{exchange}-{day}.csv"
            reason, fetched_at = None, now
            if final.is_file():
                text, served_day = final.read_text(encoding="utf-8"), day
                # T-1950: a list read from disk was fetched when its file was written, not now (live 26 Oct: Friday's
                # file read at 06:50 was reported as fetched 06:50, so contract facts looked like an early-morning list)
                fetched_at = datetime.fromtimestamp(final.stat().st_mtime, IST)
            else:
                try:
                    text, served_day = await self._get(f"/instruments/{exchange}", raw=True), day
                    if len(text.splitlines()) < 2:
                        # T-2494: a 200 with no contract row is not today's list; stored, it was served all day
                        raise KiteError("Kite returned an empty instrument list")
                except KiteError as exc:
                    self._instruments_retry_at[exchange] = time.monotonic() + INSTRUMENTS_RETRY_S
                    if cached:                        # the list already held (an older day's) stays; nothing re-read
                        self._instruments[exchange] = (day, cached[1], cached[2])
                        self.instruments_list[exchange] = {"day": cached[2], "fallback_reason": str(exc)}
                        return cached[1]
                    older = self._newest_dump(exchange, day)
                    if older is None:
                        raise
                    text, served_day, reason = _read_dump(older[1]), older[0], str(exc)
                    fetched_at = datetime.fromtimestamp(older[1].stat().st_mtime, IST)
                else:
                    older = self._newest_dump(exchange, day)
                    if older is not None and _read_dump(older[1]) == text:
                        # T-1950: Kite still serves the previous session's list (today's is not generated yet): served
                        # as THAT day's, never stored as today's, and Kite is asked again after INSTRUMENTS_RETRY_S
                        self._instruments_retry_at[exchange] = time.monotonic() + INSTRUMENTS_RETRY_S
                        served_day, reason = older[0], f"Kite still serves the {older[0]} list"
                        fetched_at = datetime.fromtimestamp(older[1].stat().st_mtime, IST)   # never "fresh today"
                if served_day == day:
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    # T-2494: written whole or not at all. A plain write cut off by a stop or a full disk left a
                    # truncated list that every later read took as the complete day (is_file above): contracts missing.
                    partial = final.with_name(final.name + ".part")
                    partial.write_text(text, encoding="utf-8")
                    os.replace(partial, final)
                    # DF-1: complete days are kept (compressed), never deleted: point-in-time contract identity.
                    from market_data.instrument_master import compress_old_dumps
                    compress_old_dumps(self.cache_dir, exchange, final)
            rows = instrument_rows(text)
            if served_day == day:
                await self._fold_into_master(exchange, date.fromisoformat(day), now, rows)
            self.instruments_fetched_at[exchange] = fetched_at.isoformat()
            self._instruments[exchange] = (day, rows, served_day)
            self.instruments_list[exchange] = {"day": served_day, "fallback_reason": reason}
            return rows

    def memory_entries(self) -> dict[str, int]:
        """T-4076: the held /quote bodies and instrument-list rows, in the units of memory_budget."""
        return {"kite_quote_cache": len(self._quote_cache),
                "instrument_rows": sum(len(held[1]) for held in self._instruments.values())}

    def _instrument_retry_due(self, exchange: str) -> bool:
        return time.monotonic() >= self._instruments_retry_at.get(exchange, 0.0)

    def _newest_dump(self, exchange: str, before: str) -> tuple[str, Path] | None:
        """(day, path) of the newest list on disk from a day before ``before`` (plain or compressed), else None."""
        found = []
        for path in self.cache_dir.glob(f"instruments-{exchange}-*.csv*"):
            m = _INSTRUMENT_FILE.match(path.name)
            if m and m["exchange"] == exchange and m["day"] < before:
                found.append((m["day"], path.suffix != ".gz", path))
        if not found:
            return None
        newest = max(found)
        return newest[0], newest[2]

    async def _fold_into_master(self, exchange: str, day: date, now: datetime, rows: list[dict]) -> None:
        """DF-1: fold a session day's complete list into the versioned master; a failure is recorded, never raised."""
        try:
            from market_data.instrument_master import MASTER_FILE, InstrumentMaster
            if self._master is None:
                self._master = InstrumentMaster(self.cache_dir / MASTER_FILE)
            await asyncio.to_thread(self._master.ingest, exchange, day, rows, now.isoformat())
            self.master_error = None
        except Exception as exc:
            self.master_error = f"{type(exc).__name__}: {exc}"[:200]

    async def historical(self, token: int | str, interval: str, start: datetime, end: datetime, oi: bool = True) -> list[list]:
        """Kite candles through the T-1520 day-piece cache (``history_days``): held days are served without a Kite
        call, and the one Kite call of a miss asks only for the range not held (never wider than the caller's)."""
        return (await self.historical_read(token, interval, start, end, oi))[0]

    async def historical_continuous(self, token: int | str, start: datetime, end: datetime) -> list[list]:
        """T-3393: Kite's continuous futures DAY candles (``continuous=1``, ``oi=1``) for the live future ``token``:
        its expired contracts' day bars stitched by Kite (shared.contracts.kite_history CONTINUOUS_*: day only, roll
        basis undocumented). Never through the day-piece cache: the stitched series is not this token's own bars and
        must not mix with them. Always the bulk lane (a backfill; the tracked key first, the shared limiter)."""
        lane = LANE.set("bulk")
        record = READ.get()
        context = UPSTREAM.set(record)              # never held: every continuous read is a Kite call (read_cost)
        if record is not None:
            record["outcome"] = "miss"
        try:
            data = await self._get(f"/instruments/historical/{int(token)}/day",
                                   params={"from": start.strftime("%Y-%m-%d %H:%M:%S"),
                                           "to": end.strftime("%Y-%m-%d %H:%M:%S"), "continuous": 1, "oi": 1})
        finally:
            UPSTREAM.reset(context)
            LANE.reset(lane)
        candles = (data or {}).get("candles") or []
        if not candles:
            self._note_http("historical", "empty")
        return candles

    async def historical_read(self, token: int | str, interval: str, start: datetime, end: datetime, oi: bool = True,
                              *, recheck: bool = False, close_reread: bool = False) -> tuple[list[list], bool]:
        """(candles, readjusted). ``recheck`` (T-2636): the range is read fresh from Kite once per token, interval and
        trading session and a re-adjusted history drops the token's held days (``HistoryDays.recheck``).
        ``close_reread`` (T-3186): the settled read of the newest day candles (``HistoryDays.reread_close``)."""
        async def fetch(span_from: datetime, span_to: datetime):
            params = {"from": span_from.strftime("%Y-%m-%d %H:%M:%S"), "to": span_to.strftime("%Y-%m-%d %H:%M:%S"),
                      "oi": int(oi)}
            data = await self._get(f"/instruments/historical/{token}/{interval}", params=params)
            candles = (data or {}).get("candles") or []
            if not candles:
                self._note_http("historical", "empty")
            return candles
        record, started = READ.get(), time.perf_counter()
        record = {} if record is None else record
        context = UPSTREAM.set(record)
        candles: list = []
        readjusted = False
        try:
            if close_reread:
                candles, readjusted = await self.candle_cache.reread_close(token, interval, start, end, oi, fetch,
                                                                           caller=CALLER.get(), record=record)
            elif recheck:
                candles, readjusted = await self.candle_cache.recheck(token, interval, start, end, oi, fetch,
                                                                      caller=CALLER.get(), record=record)
            else:
                stream = self.stream_tail.bars if self.stream_tail is not None and not oi else None
                candles = await self.candle_cache.get(token, interval, start, end, oi, fetch, caller=CALLER.get(),
                                                      record=record, stream=stream)
        except BaseException:
            record["outcome"] = "error"
            raise
        finally:
            UPSTREAM.reset(context)
            self._observe_upstream("historical", f"historical:{token}:{interval}", record, started,
                                   _newest_bar_age(candles))
        return candles, readjusted
