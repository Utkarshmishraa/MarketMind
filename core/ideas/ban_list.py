"""F&O derivatives ban list store.

NSE publishes a daily F&O ban list; any stock on it may not have new position
opens.  This module persists that list in the Orchestrator database and
exposes a fast in-process check used by the idea-generation pipeline.

The ban list is replaced as a whole each day via ``set_ban_list()``.
``is_banned()`` is synchronous and cheap — it reads the last-set in-memory
snapshot so hot paths (intraday pass) incur no I/O.

T-396: every NSE fetch attempt (timer slot, nightly batch, "Retry NSE fetch") is recorded with its error, and a
loaded list keeps its source, the file's own "Securities in Ban For Trade Date" and when it was fetched, so the
Session page can show what was read and why a check FAILs. ``ban_state()`` is that page's read model; it fails
CLOSED: only a list stored for today passes, and an unreadable calendar is treated as a trading day.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

from ideas.storage import Repository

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
-- T-396: one row per NSE fetch attempt (also failures, with the error), newest read first.
CREATE TABLE IF NOT EXISTS fno_ban_list_attempts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    attempted_at    TEXT    NOT NULL,
    trigger         TEXT    NOT NULL,
    status          TEXT    NOT NULL,
    error           TEXT,
    file_trade_date TEXT,
    symbols_json    TEXT,
    source_url      TEXT,
    fetched_at      TEXT
);
CREATE INDEX IF NOT EXISTS fno_ban_list_attempts_at ON fno_ban_list_attempts (attempted_at);
-- T-991: NSE Clearing's per-stock MWPL and Future Equivalent OI of one trade date (combineoi file), for the near-ban
-- warning on option cards. Display only: no gate or approval reads it.
CREATE TABLE IF NOT EXISTS fno_mwpl_levels (
    symbol             TEXT    NOT NULL,
    as_of_date         TEXT    NOT NULL,
    mwpl               REAL    NOT NULL,
    futeq_oi           REAL    NOT NULL,
    no_fresh_positions INTEGER NOT NULL,
    source_url         TEXT,
    fetched_at         TEXT,
    PRIMARY KEY (symbol, as_of_date)
);
"""
# T-396: provenance of a loaded list, added to ledgers created before it existed.
_LOAD_COLUMNS = {"file_trade_date": "TEXT", "fetched_at": "TEXT", "source_url": "TEXT"}


SYMBOL_PATTERN = re.compile(r"[A-Z0-9&\-]{1,32}")
MAX_SYMBOLS = 500
SOURCES = ("NSE", "MANUAL")
# TIMER = a batches.yaml loop.ban_list_slots_ist slot, BATCH = nightly market_events job, RETRY = "Retry NSE fetch" on the Session page.
TRIGGERS = ("TIMER", "BATCH", "RETRY")
ATTEMPT_STATUSES = ("OK", "FAILED")


def _utc_iso(value: datetime | str) -> str:
    """Aware UTC ISO text (stored that way so text comparison orders by time); naive values are read as UTC."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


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


from ideas.clock import IST


# T-991 near-ban warning levels (market rules, primary sources; also data.events_fo_ban in settings_registry.yaml):
# - 60 %: NSE circular NSE/SURV/71090 (Ref. 849/2025), 31 Oct 2025, Annexure 1 item 1.4: exchanges broadcast an MWPL
#   utilisation message once FutEq OI in a security "exceeds 60% of the MWPL",
#   https://nsearchives.nseindia.com/content/circulars/SURV71090.pdf (retrieved 29 Oct 2026).
# - 95 %: SEBI/HO/MRD/TPD-1/P/CIR/2025/79, 29 May 2025, para 5.2.6 (end-of-day test of market wide FutEq OI against
#   95% of MWPL) and 5.3.1 / 5.3.2 (ban period: trade only to reduce positions, FutEq OI must fall end of day),
#   https://www.sebi.gov.in/sebi_data/attachdocs/may-2025/1748521484014.pdf (retrieved 29 Oct 2026).
NEAR_BAN_ALERT_PCT = 60.0
# T-3552: the 95% ban test has one home, with the 80% exit (shared.contracts.forward_events, NSE Clearing Position Limits)
from shared.contracts.forward_events import BAN_ENTRY_PCT as BAN_PCT  # noqa: E402
MWPL_MAX_AGE_DAYS = 5   # calendar days; an older file is unknown, never shown as today's level
NEAR_BAN_SOURCE = "NSE Clearing combined OI (MWPL, Future Equivalent OI)"


def near_ban_fact(symbol: str | None, level: dict | None) -> dict | None:
    """T-991: the plain near-ban warning for an option card from NSE's published MWPL and FutEq OI, with its as_of date.
    Advice only: no gate, approval or size reads it. None (the card shows nothing) when the level is unknown or below
    NSE's 60% alert level; never a made-up 0."""
    if not isinstance(level, dict) or not level.get("as_of_date"):
        return None
    try:
        mwpl, futeq = float(level.get("mwpl")), float(level.get("futeq_oi"))
    except (TypeError, ValueError):
        return None
    if not mwpl > 0 or futeq < 0:
        return None
    pct = futeq / mwpl * 100
    no_fresh = level.get("no_fresh_positions") is True
    if pct < NEAR_BAN_ALERT_PCT and not no_fresh:
        return None
    shown = int(pct * 10) / 10   # rounded down: 94.97 never reads as 95.0
    as_of = str(level["as_of_date"])
    if no_fresh or pct > BAN_PCT:
        state = "BAN"
        text = (f"In the F&O ban: open interest at {shown:g}% of the market-wide limit (NSE, as of {as_of}); "
                f"new positions are barred above {BAN_PCT:g}%, trades may only reduce a position")
    else:
        state = "NEAR"
        text = (f"Near the F&O ban: open interest at {shown:g}% of the market-wide limit (NSE, as of {as_of}); "
                f"new positions are barred at {BAN_PCT:g}%")
    return {"state": state, "text": text, "pct": shown, "as_of": as_of,
            "symbol": str(symbol or level.get("symbol") or "").upper() or None,
            "no_fresh_positions": no_fresh, "source": NEAR_BAN_SOURCE, "source_url": level.get("source_url"),
            "levels": {"alert_pct": NEAR_BAN_ALERT_PCT, "ban_pct": BAN_PCT},
            "information_only": True, "basis": "delta-adjusted (Future Equivalent) OI / MWPL; advice only"}


MWPL_SYMBOL = re.compile(r"[A-Z0-9&\-]{1,32}")


def normalise_mwpl_rows(raw) -> list[dict]:
    """T-2284: the pushed MWPL rows checked before anything is written (fail closed: one bad row refuses the whole
    file, so a half-read file never understates how close a stock is to the ban). Raises ValueError."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("rows must be a non-empty list")
    out, seen = [], set()
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("every row must be an object")
        symbol = str(row.get("symbol") or "").upper().strip()
        if not MWPL_SYMBOL.fullmatch(symbol) or symbol in seen:
            raise ValueError(f"bad or repeated symbol {symbol[:32]!r}")
        try:
            mwpl, futeq = float(row["mwpl"]), float(row["futeq_oi"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{symbol}: mwpl and futeq_oi must be numbers") from exc
        if not (0 < mwpl < float("inf")) or not (0 <= futeq < float("inf")):
            raise ValueError(f"{symbol}: mwpl must be > 0 and futeq_oi >= 0")
        if not isinstance(row.get("no_fresh_positions"), bool):
            raise ValueError(f"{symbol}: no_fresh_positions must be true or false")
        seen.add(symbol)
        out.append({"symbol": symbol, "mwpl": mwpl, "futeq_oi": futeq, "no_fresh_positions": row["no_fresh_positions"]})
    return out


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
        # Shared plumbing: WAL + busy_timeout come from Repository.connect() (CLAUDE.md), not a private connector.
        with Repository(self._db).connect() as conn:
            yield conn

    @staticmethod
    def _schema(conn: sqlite3.Connection) -> None:
        conn.executescript(_DDL)
        have = {row[1] for row in conn.execute("PRAGMA table_info(fno_ban_list_loads)")}
        for column, kind in _LOAD_COLUMNS.items():
            if column not in have:
                conn.execute(f"ALTER TABLE fno_ban_list_loads ADD COLUMN {column} {kind}")

    def initialize(self) -> None:
        with self._connect() as conn:
            self._schema(conn)

    def set_ban_list(self, symbols: list[str], as_of: date, source: str = "MANUAL", *,
                     file_trade_date: date | None = None, fetched_at: datetime | str | None = None,
                     source_url: str | None = None) -> None:
        """Replace the ban list for *as_of* date.  Existing rows for that date
        are deleted and new ones inserted atomically. T-396: the file's own trade date, the fetch time and the
        source URL are kept with the load when known.
        T-3182: a reload of the same date keeps when the list, and each symbol on it, was FIRST known (``fetched_at`` says
        the last fetch). The 16:00 batch reload re-stamped both, so a replay's rewind could not tell the list had been held
        at that morning's open."""
        added_at = datetime.now(timezone.utc).isoformat()
        date_str = as_of.isoformat()
        with self._connect() as conn:
            self._schema(conn)
            known = {row[0]: row[1] for row in conn.execute(
                "SELECT symbol, added_at FROM fno_ban_list WHERE as_of_date = ?", (date_str,))}
            first = conn.execute("SELECT loaded_at FROM fno_ban_list_loads WHERE as_of_date = ?", (date_str,)).fetchone()
            conn.execute("DELETE FROM fno_ban_list WHERE as_of_date = ?", (date_str,))
            conn.executemany(
                "INSERT INTO fno_ban_list (symbol, as_of_date, source, added_at) VALUES (?, ?, ?, ?)",
                [(s.upper().strip(), date_str, source, known.get(s.upper().strip(), added_at)) for s in symbols if s.strip()],
            )
            conn.execute("INSERT OR REPLACE INTO fno_ban_list_loads (as_of_date, source, symbols, loaded_at, "
                         "file_trade_date, fetched_at, source_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (date_str, source, len([s for s in symbols if s.strip()]), first[0] if first else added_at,
                          file_trade_date.isoformat() if file_trade_date else None,
                          _utc_iso(fetched_at) if fetched_at else None, (source_url or None)))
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
            self._schema(conn)
            return conn.execute("SELECT 1 FROM fno_ban_list_loads WHERE as_of_date = ?",
                                (as_of.isoformat(),)).fetchone() is not None

    def list_loads(self, limit: int = 30) -> list[dict]:
        """Recent load-ledger rows (also lists that ban nothing), newest date first."""
        with self._connect() as conn:
            self._schema(conn)
            rows = conn.execute("SELECT as_of_date, source, symbols, loaded_at, file_trade_date, fetched_at, source_url "
                                "FROM fno_ban_list_loads ORDER BY as_of_date DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def load_for(self, as_of: date) -> dict | None:
        """T-396: the stored list for *as_of* with its provenance and names (sorted), or None when none was loaded."""
        with self._connect() as conn:
            self._schema(conn)
            row = conn.execute("SELECT as_of_date, source, symbols, loaded_at, file_trade_date, fetched_at, source_url "
                               "FROM fno_ban_list_loads WHERE as_of_date = ?", (as_of.isoformat(),)).fetchone()
            names = [r["symbol"] for r in conn.execute(
                "SELECT symbol FROM fno_ban_list WHERE as_of_date = ? ORDER BY symbol", (as_of.isoformat(),))]
        if row is None:
            return None
        load = dict(row)
        load.update(count=load.pop("symbols"), names=names)
        return load

    def record_attempt(self, *, attempted_at: datetime | str, trigger: str, status: str, error: str | None = None,
                       file_trade_date: date | str | None = None, symbols: list[str] | None = None,
                       source_url: str | None = None, fetched_at: datetime | str | None = None) -> dict:
        """T-396: record one NSE fetch attempt (OK or FAILED with its error). Returns the stored row."""
        if trigger not in TRIGGERS:
            raise ValueError(f"trigger must be one of {', '.join(TRIGGERS)}")
        if status not in ATTEMPT_STATUSES:
            raise ValueError(f"status must be one of {', '.join(ATTEMPT_STATUSES)}")
        trade = date.fromisoformat(str(file_trade_date)).isoformat() if file_trade_date else None
        names = normalise_symbols(symbols) if symbols is not None else None
        row = (_utc_iso(attempted_at), trigger, status, (str(error)[:300] if error else None), trade,
               json.dumps(names) if names is not None else None, (str(source_url)[:300] if source_url else None),
               _utc_iso(fetched_at) if fetched_at else None)
        with self._connect() as conn:
            self._schema(conn)
            cursor = conn.execute("INSERT INTO fno_ban_list_attempts (attempted_at, trigger, status, error, "
                                  "file_trade_date, symbols_json, source_url, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
            new_id = cursor.lastrowid
        return self.attempts(limit=1, attempt_id=new_id)[0]

    def attempts(self, since: datetime | None = None, limit: int = 20, attempt_id: int | None = None) -> list[dict]:
        """Recorded attempts (newest first), optionally only those at or after *since*."""
        where, args = [], []
        if since is not None:
            where.append("attempted_at >= ?"); args.append(_utc_iso(since))
        if attempt_id is not None:
            where.append("id = ?"); args.append(attempt_id)
        sql = ("SELECT id, attempted_at, trigger, status, error, file_trade_date, symbols_json, source_url, fetched_at "
               "FROM fno_ban_list_attempts" + (f" WHERE {' AND '.join(where)}" if where else "") +
               " ORDER BY attempted_at DESC, id DESC LIMIT ?")
        with self._connect() as conn:
            self._schema(conn)
            rows = conn.execute(sql, (*args, int(limit))).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            names = json.loads(item.pop("symbols_json")) if item.get("symbols_json") else None
            item.update(names=names, count=len(names) if names is not None else None)
            out.append(item)
        return out

    def last_attempt_at(self) -> datetime | None:
        rows = self.attempts(limit=1)
        return datetime.fromisoformat(rows[0]["attempted_at"]) if rows else None

    def is_banned(self, symbol: str, as_of: date | None = None) -> bool:
        """Return True if *symbol* is in the F&O ban list for *as_of*."""
        return symbol.upper().strip() in self.banned_symbols(as_of)

    def set_mwpl_levels(self, as_of: date, rows: list[dict], *, source_url: str | None = None,
                        fetched_at: datetime | str | None = None) -> int:
        """T-991: replace the MWPL / FutEq OI rows of *as_of* (market_events.sources.parse_combined_oi rows)."""
        stamp = _utc_iso(fetched_at) if fetched_at else None
        values = [(str(r["symbol"]).upper().strip(), as_of.isoformat(), float(r["mwpl"]), float(r["futeq_oi"]),
                   1 if r.get("no_fresh_positions") else 0, source_url or None, stamp) for r in rows]
        with self._connect() as conn:
            self._schema(conn)
            conn.execute("DELETE FROM fno_mwpl_levels WHERE as_of_date = ?", (as_of.isoformat(),))
            conn.executemany("INSERT INTO fno_mwpl_levels (symbol, as_of_date, mwpl, futeq_oi, no_fresh_positions, "
                             "source_url, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?)", values)
        return len(values)

    def mwpl_summary(self) -> dict:
        """T-2284: the newest stored MWPL trade date, its row count and provenance (System / live check read)."""
        with self._connect() as conn:
            self._schema(conn)
            row = conn.execute("SELECT as_of_date, COUNT(*) AS rows, MAX(source_url) AS source_url, "
                               "MAX(fetched_at) AS fetched_at FROM fno_mwpl_levels GROUP BY as_of_date "
                               "ORDER BY as_of_date DESC LIMIT 1").fetchone()
        if row is None:
            return {"as_of": None, "rows": 0, "source_url": None, "fetched_at": None, "source": NEAR_BAN_SOURCE}
        return {"as_of": row["as_of_date"], "rows": int(row["rows"]), "source_url": row["source_url"],
                "fetched_at": row["fetched_at"], "source": NEAR_BAN_SOURCE}

    def mwpl_level(self, symbol: str, today: date, max_age_days: int = MWPL_MAX_AGE_DAYS) -> dict | None:
        """T-991: the newest stored MWPL row of *symbol* dated on or before *today* and at most *max_age_days*
        calendar days old; None when none (unknown: the card then shows nothing)."""
        with self._connect() as conn:
            self._schema(conn)
            row = conn.execute("SELECT symbol, as_of_date, mwpl, futeq_oi, no_fresh_positions, source_url, fetched_at "
                               "FROM fno_mwpl_levels WHERE symbol = ? AND as_of_date <= ? AND as_of_date >= ? "
                               "ORDER BY as_of_date DESC LIMIT 1",
                               (str(symbol or "").upper().strip(), today.isoformat(),
                                (today - timedelta(days=max_age_days)).isoformat())).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["no_fresh_positions"] = bool(out["no_fresh_positions"])
        return out

    def list_all(self, limit: int = 90) -> list[dict]:
        """Return recent ban list entries, newest date first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT symbol, as_of_date, source, added_at FROM fno_ban_list "
                "ORDER BY as_of_date DESC, symbol ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]


# ── T-396: state for the Session page and the in-process "Retry NSE fetch" ──────────────────────────────────────────

def attempts_window_start(today: date, evening_cutoff: str = "16:00") -> datetime:
    """Attempts that concern *today's* list: from the previous day's evening cutoff (the evening file is for the next
    trading day, market_events.yaml nse_fo_ban.evening_cutoff_ist) onwards."""
    hour, minute = (int(part) for part in str(evening_cutoff or "16:00").split(":"))
    return datetime.combine(today - timedelta(days=1), time(hour, minute), IST)


def ban_state(store: BanListStore, *, today: date, trading_day: bool | None, calendar_note: str = "",
              evening_cutoff: str = "16:00", source_url: str = "", retry_gap_seconds: float = 60,
              now: datetime | None = None, calendar: Callable[[date], tuple[bool | None, str]] | None = None) -> dict:
    """Read model for the Session page's ban-list check. PASS when a list (possibly "no bans") is stored for today;
    N/A only when the verified calendar says today is not a trading day. User 9 Oct 2026: when today's list is missing
    the gates use the most recent previous trading day's list (ideas/ban_gate.py, within FALLBACK_TRADING_DAYS) and this
    reads WARN with basis PREVIOUS_DAY and the label; only with no list from the last 3 trading days is it FAIL (fail
    closed). *calendar* is the market calendar used to find the previous trading day (default: ban_gate.trading_day)."""
    from ideas.ideas import ban_gate   # lazy: ban_gate imports the risk gate
    now = now or datetime.now(timezone.utc)
    load = store.load_for(today)
    attempts = store.attempts(since=attempts_window_start(today, evening_cutoff))
    last_any = store.last_attempt_at()
    wait = 0
    if last_any is not None:
        wait = max(0, int(round(retry_gap_seconds - (now - last_any).total_seconds())))
    latest_ok = next((a for a in attempts if a["status"] == "OK"), None)
    fallback = None
    if load is None and trading_day is not False:
        try:
            prev = ban_gate.fallback_day(store, today, calendar)
        except Exception:  # noqa: BLE001 - unreadable: no fallback, fail closed
            prev = None
        if prev is not None:
            fallback = {"as_of_date": prev.isoformat(), "label": ban_gate.previous_day_label(prev),
                        "list": store.load_for(prev)}
    if load is not None:
        check, reason = "PASS", ""
    elif trading_day is False:
        check, reason = "N/A", "not a trading day (exchange calendar)"
    elif fallback is not None:
        check, reason = "WARN", fallback["label"]
    else:
        reason = f"no F&O ban list stored for {today.isoformat()}"
        if trading_day is None:
            reason += f" (calendar {calendar_note or 'unreadable'}: treated as a trading day)"
        if latest_ok and latest_ok.get("file_trade_date") and latest_ok["file_trade_date"] != today.isoformat():
            reason += f"; the last file fetched names trade date {latest_ok['file_trade_date']}, not today"
        reason += f"; no list from the last {ban_gate.FALLBACK_TRADING_DAYS} trading days either (fails closed)"
        check = "FAIL"
    return {"today": today.isoformat(), "trading_day": trading_day, "calendar_note": calendar_note,
            "check": check, "reason": reason, "list": load, "attempts": attempts,
            "basis": "TODAY" if load is not None else "PREVIOUS_DAY" if fallback else "NONE", "fallback": fallback,
            "source_url": source_url,
            "retry": {"method": "POST", "path": "/api/ideas/ban-list/fetch", "min_gap_seconds": int(retry_gap_seconds),
                      "wait_seconds": wait},
            "observed_at": now.isoformat()}


def fetch_now(store: BanListStore, events_config: dict, *, trigger: str = "RETRY", http=None,
              now: Callable[[], datetime] | None = None) -> dict:
    """One polite fetch of NSE fo_secban.csv in this process (the "Retry NSE fetch" button), through the same
    download + parse code as the timer (market_events.service: one request, slot timeout), then the list is stored here
    with its provenance and the attempt is recorded either way. Returns the attempt row. T-1640: the event store
    belongs to the jobs service (read-only here), so this path never writes it; the next timer slot updates it."""
    from market_events import service as events_service   # lazy: keeps the Orchestrator import light

    clock = now or (lambda: datetime.now(timezone.utc))
    attempted = clock()
    cfg = (events_config.get("sources") or {}).get("nse_fo_ban") or {}
    url = cfg.get("url") or ""
    try:
        results = events_service.download(events_config, only=["nse_fo_ban"], http=http, now=lambda: attempted,
                                          push=False, ban_slot=True, trigger=trigger, store_events=False)
        result = results.get("nse_fo_ban") or {"status": "UNAVAILABLE", "reason": "nse_fo_ban is disabled in market_events.yaml"}
    except Exception as exc:  # noqa: BLE001 - any failure is a FAILED attempt with its reason, never a silent pass
        result = {"status": "UNAVAILABLE", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
    if result.get("status") == "OK":
        trade_date = date.fromisoformat(result["trade_date"])
        symbols = normalise_symbols(result.get("symbols") or [])
        fetched_at = result.get("fetched_at") or attempted
        store.set_ban_list(symbols, as_of=trade_date, source="NSE", file_trade_date=trade_date,
                           fetched_at=fetched_at, source_url=url)
        return store.record_attempt(attempted_at=attempted, trigger=trigger, status="OK", file_trade_date=trade_date,
                                    symbols=symbols, source_url=url, fetched_at=fetched_at)
    return store.record_attempt(attempted_at=attempted, trigger=trigger, status="FAILED",
                                error=str(result.get("reason") or result.get("error") or "unknown error"), source_url=url)
