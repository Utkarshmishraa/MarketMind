"""T-400.2 capital base: Kite start-of-day cash, frozen for the IST day. Decision support only, nothing enforced.

The base is read once a day from the server's read-only margins route (`GET /broker/kite/margins`, T-400.1: only
`opening_balance`, `live_balance`, `collateral`, `fetched_at`, `source`). The FIRST successful read at or after the
pre-open (config/session_schedule.yaml, FO preopen start) is stored for that IST date and every later read the same
day keeps it, so a morning win never raises the afternoon's 1R and a loss is not counted twice (it is already in the
daily budget). Live cash (`live_balance`) is taken from each read and is used only for "lots by cash".

Review M8: Kite documents `opening_balance` only as "Opening balance at the day start". Until the live machine shows
whether it includes pledged collateral, the base is `opening_balance - collateral` (conservative) and its source says
"collateral relation unverified". Unknown, non-finite or non-positive numbers give UNAVAILABLE, never a guess.

Storage: one row per IST date through `Repository.connect()` (WAL + busy_timeout). Without a bound repository (tests,
scripts) the first read of the day is held in memory for the process.
"""
from __future__ import annotations

import json
import threading
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from orchestrator.numeric import finite_number as _num

IST = timezone(timedelta(hours=5, minutes=30))
SOURCE = "KITE_MARGINS"
SOURCE_UNVERIFIED = "KITE_MARGINS (collateral relation unverified)"
SOURCE_CAPPED = "KITE_CAPPED_BY_SETTING"
RELATIONS = ("UNVERIFIED", "INCLUDED", "EXCLUDED")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS capital_snapshots (
    day TEXT PRIMARY KEY, first_read_at TEXT NOT NULL, payload TEXT NOT NULL
);
"""

_repo = None
_memory: dict[str, dict] = {}
_lock = threading.Lock()
_stored_days: set[str] = set()   # T-793: IST days whose first-read row is already stored


def bind(repository) -> None:
    """Use this Orchestrator repository for the daily rows (api.py binds it at start)."""
    global _repo
    _repo = repository
    _stored_days.clear()


def reset_memory() -> None:
    _memory.clear()
    _stored_days.clear()


def margins_from_body(body: Any) -> tuple[dict | None, str | None]:
    """The T-400.1 body -> {opening_balance, live_balance, collateral, fetched_at} or (None, reason)."""
    if not isinstance(body, dict):
        return None, "Kite margins unavailable: no readable body"
    if body.get("source") != SOURCE:
        return None, "Kite margins unavailable: the body is not from the Kite margins route"
    out = {k: _num(body.get(k)) for k in ("opening_balance", "live_balance", "collateral")}
    out["fetched_at"] = body.get("fetched_at") if isinstance(body.get("fetched_at"), str) else None
    return out, None


def preopen_start(day: date) -> time | None:
    """Pre-open start of the F&O segment for ``day`` from the session schedule (09:00 in the CAS era)."""
    try:
        import market_schedule
        window = market_schedule.load().window(day, "FO", "preopen")
    except Exception:  # noqa: BLE001 - an unreadable schedule means the read time cannot be judged
        return None
    return window[0] if window else None


def initialize(repository=None) -> None:
    """T-948: create the table at Orchestrator startup (api.py lifespan); a read never creates it."""
    repository = repository if repository is not None else _repo
    if repository is not None:
        with repository.connect() as conn:
            conn.executescript(_SCHEMA)


def _get(day: str) -> dict | None:
    """Today's stored row (read only; a missing table is "not stored yet")."""
    if _repo is None:
        return _memory.get(day)
    import sqlite3
    try:
        with _repo.connect(busy_ms=500) as conn:
            row = conn.execute("SELECT payload FROM capital_snapshots WHERE day=?", (day,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return None
    return json.loads(row["payload"]) if row else None


def _put_first(day: str, payload: dict) -> dict:
    """Insert the day's row unless one exists (the first successful read wins); returns the stored row."""
    if _repo is None:
        with _lock:
            return _memory.setdefault(day, payload)
    with _repo.connect() as conn:
        conn.executescript(_SCHEMA)
        conn.execute("INSERT OR IGNORE INTO capital_snapshots (day, first_read_at, payload) VALUES (?,?,?)",
                     (day, payload["first_read_at"], json.dumps(payload, sort_keys=True, allow_nan=False)))
        row = conn.execute("SELECT payload FROM capital_snapshots WHERE day=?", (day,)).fetchone()
    return json.loads(row["payload"])


def _first_read(margins: dict | None, now: datetime) -> dict | None:
    """The row this read would store as the day's first read (usable opening balance, at or after the pre-open)."""
    local = now.astimezone(IST)
    if margins is None or _num(margins.get("opening_balance")) is None:
        return None
    start = preopen_start(local.date())
    if start is None or local.time() < start:
        return None
    return {"day": local.date().isoformat(), "first_read_at": local.isoformat(timespec="seconds"),
            "fetched_at": margins.get("fetched_at"), "opening_balance": margins.get("opening_balance"),
            "collateral": margins.get("collateral")}


def stored_today(now: datetime) -> bool:
    return now.astimezone(IST).date().isoformat() in _stored_days


def record(margins: dict | None, now: datetime) -> dict | None:
    """WRITER (the capital-snapshot worker, risk_budget_router.snapshot_worker; T-948): store the first usable read of
    the IST day taken at or after the pre-open; returns today's stored row (or None). A read before the pre-open is not
    stored (yesterday's balance could still be shown)."""
    day = now.astimezone(IST).date().isoformat()
    payload = _first_read(margins, now) if day not in _stored_days else None
    if payload is not None:
        # T-793: the first read wins, so once the day's row is stored no later read needs the write lock.
        _put_first(day, payload)
        _stored_days.add(day)
    try:
        return _get(day)
    except Exception:  # noqa: BLE001 - an unreadable store is "not read yet", never a number
        return None


def view(margins: dict | None, now: datetime) -> dict | None:
    """READ path (T-948: a GET never writes): today's stored row, or, before the worker has stored one, the row this
    read would store (the same first-read rule, kept in memory only). None when neither exists."""
    try:
        row = _get(now.astimezone(IST).date().isoformat())
    except Exception:  # noqa: BLE001 - an unreadable store is "not read yet", never a number
        row = None
    return row if row is not None else _first_read(margins, now)


def capital(cfg: dict, margins: dict | None, margins_reason: str | None, now: datetime, *, persist: bool = False) -> dict:
    """The capital block of the risk budget: base (frozen), its source and time, and the live cash of this read.
    Every unknown is None with a reason in ``unavailable``; nothing is invented. ``persist`` (the worker only, T-948)
    stores the day's first read; a read (default) shows the stored row or the projected first read, writing nothing."""
    eq = cfg.get("equity") if isinstance(cfg.get("equity"), dict) else {}
    relation = str(eq.get("collateral_in_opening_balance") or "UNVERIFIED").upper()
    if relation not in RELATIONS:
        relation = "UNVERIFIED"
    cap = None   # T-882: no personal capital cap (the base is the Kite fact; the cap key is ignored if present)
    row = record(margins, now) if persist else view(margins, now)
    out: dict[str, Any] = {"base": None, "source": "UNKNOWN", "as_of": None, "kite_fetched_at": None,
                           "opening_balance": None, "collateral": None, "collateral_relation": relation,
                           "cap_rupees": cap, "cap_binds": False, "live_cash": None, "live_cash_as_of": None,
                           "unavailable": {}, "notes": []}
    if eq.get("manual_rupees") is not None and eq.get("trading_capital_cap_rupees") is None:
        out["notes"].append("risk_budget.equity.manual_rupees is ignored: no personal capital cap exists (T-882).")
    if margins is not None:
        live = _num(margins.get("live_balance"))
        out["live_cash"] = live if live is not None and live >= 0 else None
        out["live_cash_as_of"] = margins.get("fetched_at")
        if out["live_cash"] is None:
            out["unavailable"]["live_cash"] = "Kite live_balance missing or not a usable number"
    else:
        out["unavailable"]["live_cash"] = margins_reason or "Kite margins unavailable"
    if row is None:
        local = now.astimezone(IST)
        start = preopen_start(local.date())
        why = margins_reason or "Kite margins not read yet today"
        if margins is not None and start is not None and local.time() < start:
            why = f"Kite margins are read from the pre-open ({start.strftime('%H:%M')} IST); not read yet today"
        out["unavailable"]["base"] = why
        return out
    opening, collateral = _num(row.get("opening_balance")), _num(row.get("collateral"))
    out.update(as_of=row.get("first_read_at"), kite_fetched_at=row.get("fetched_at"), opening_balance=opening,
               collateral=collateral)
    if opening is None or opening <= 0:
        out["unavailable"]["base"] = "Kite opening_balance is not a positive number (a debit balance cannot size anything)"
        return out
    if relation == "EXCLUDED":
        base, source = opening, SOURCE
    else:
        if collateral is None:
            out["unavailable"]["base"] = ("Kite collateral is unknown and whether opening_balance includes it is "
                                          "unverified: the base cannot be taken conservatively")
            return out
        base = opening - max(0.0, collateral)
        source = SOURCE if relation == "INCLUDED" or collateral <= 0 else SOURCE_UNVERIFIED
        if relation == "UNVERIFIED" and collateral > 0:
            out["notes"].append("Base = opening_balance - collateral until the live machine shows whether Kite's "
                                "opening_balance includes pledged collateral (review M8).")
    if base <= 0:
        out["unavailable"]["base"] = "start-of-day cash after collateral is not positive"
        return out
    if cap is not None and cap < base:
        base, source = cap, SOURCE_CAPPED
        out["cap_binds"] = True
        out["notes"].append("Base = your trading_capital_cap_rupees, lower than the Kite start-of-day cash.")
    out.update(base=round(base, 2), source=source)
    return out
