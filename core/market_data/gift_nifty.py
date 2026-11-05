"""T-2764 (owner 4 Nov 2026): GIFT NIFTY (NSE IX) quotes recorded off-market and the implied NIFTY open they give.

RESEARCH until proven: an estimate of the gap at the next NSE open, scored against every open it estimated; never a
forecast until ``estimate.proven_after_sessions`` sessions are scored with a stated error, never a gate, never an order.

- Contract (owner 5 Nov 2026: read what Kite shows): the GIFT NIFTY index row of Kite's NSEIX instruments dump
  (segment INDICES, resolved by exchange + segment + name), and only when the dump holds no such row the near-month
  future (exchange + name + type); no hard-coded token (config/gift_nifty.yaml, sources there). A row that does not
  look like GIFT NIFTY is refused, and every quote is checked against the contract (token, a real and recent
  timestamp, a price near NIFTY): the forum-reported oddity answered "NSEIX:GIFT NIFTY" with another contract.
- Recording: ``record`` makes ONE read-only Kite /quote call (GIFT + NIFTY 50) through the shared client and limiter;
  the jobs loop calls it at its fixed reads (config/batches.yaml loop.gift_nifty: before the close, night, morning
  with retries while Kite is not logged in, pre-open, and a start-up read). Rows go to
  ``<market-data cache>/gift_nifty.sqlite3`` (shared.observability.sqlite_pool: WAL + busy_timeout), owned here.
- Basis of session S = GIFT price nearest S's index close (INDEX.close; the read just before the close) - NIFTY's
  close of S (its last value at the first read after the official close, INDEX.official_close, and before the next
  pre-open). Implied open of the next session = GIFT now - that basis; gap % vs NIFTY's close.
- Approximate basis (owner 5 Nov 2026): when no basis was recorded at the previous close, the live estimate (never the
  scorer) uses GIFT's previous close as Kite reports it minus NIFTY's official close of that session (the last-session
  close market-data serves), labelled APPROXIMATE_BASIS with a widened range (estimate.approximate_basis, UNCALIBRATED).
- Scorer: after a session S opened, the latest estimate made before S's open is compared with NIFTY's actual open of
  S (error in points and %, direction hit). ``summary`` = n sessions, mean absolute error, direction hit rate.
Session times come only from shared.session (the one session owner); IST throughout.
"""
from __future__ import annotations

import asyncio
import math
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import shared.session
from shared.contracts.session_date import IST   # the one IST zone
from shared.observability.sqlite_pool import pooled_connection

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "gift_nifty.yaml"
RESEARCH, MEASURED = "RESEARCH", "MEASURED"
ADVISORY = "Estimate from GIFT NIFTY (NSE IX); advisory only, never an order"
RECORDED_BASIS = "NSE_CLOSE (GIFT read at the NSE close)"
APPROXIMATE_BASIS = "KITE_PREVIOUS_CLOSE (approximate: not taken at the NSE close)"
APPROXIMATE = "APPROXIMATE"

SCHEMA = """
CREATE TABLE IF NOT EXISTS gift_quotes (
    at TEXT NOT NULL PRIMARY KEY, target_session TEXT NOT NULL, tradingsymbol TEXT NOT NULL, instrument_token INTEGER,
    expiry TEXT NOT NULL, ltp REAL NOT NULL, quote_time TEXT, nifty_ltp REAL, nifty_open REAL
);
CREATE INDEX IF NOT EXISTS gift_quotes_target ON gift_quotes (target_session, at);
CREATE TABLE IF NOT EXISTS gift_basis (
    session TEXT NOT NULL PRIMARY KEY, tradingsymbol TEXT NOT NULL, gift_at TEXT NOT NULL, gift_ltp REAL NOT NULL,
    nifty_close REAL NOT NULL, basis REAL NOT NULL, recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gift_scores (
    session TEXT NOT NULL PRIMARY KEY, estimate_at TEXT NOT NULL, implied_open REAL NOT NULL, implied_gap_pct REAL NOT NULL,
    previous_close REAL NOT NULL, actual_open REAL NOT NULL, actual_gap_pct REAL NOT NULL, error_points REAL NOT NULL,
    error_pct REAL NOT NULL, direction_hit INTEGER NOT NULL, scored_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gift_reads (
    at TEXT NOT NULL PRIMARY KEY, slot TEXT, status TEXT NOT NULL, detail TEXT
);
CREATE TABLE IF NOT EXISTS gift_slot_scores (
    session TEXT NOT NULL, slot TEXT NOT NULL, status TEXT NOT NULL, reason TEXT, read_at TEXT, gift_ltp REAL,
    basis REAL, basis_at TEXT, implied_open REAL, implied_gap_pct REAL, previous_close REAL, actual_open REAL,
    actual_gap_pct REAL, error_points REAL, error_pct REAL, direction_hit INTEGER, scored_at TEXT NOT NULL,
    PRIMARY KEY (session, slot)
);
"""
SCORED, UNSCORED = "SCORED", "UNSCORED"
HISTORY_SOURCE = "KITE_HISTORY (GIFT NIFTY minute bars)"
BATCHES_PATH = CONFIG_PATH.parent / "batches.yaml"
# The fixed reads of the jobs loop (config/batches.yaml loop.gift_nifty) that the daily history score scores, and the
# day each one is read on: the night read the evening before, the morning and pre-open reads on the session day.
SLOT_KEYS = {"night": ("previous", "night_read_ist"), "morning": ("session", "morning_read_ist"),
             "preopen": ("session", "preopen_read_ist")}


class GiftMismatch(ValueError):
    """The dump row or the quote is not the GIFT NIFTY contract (refused, never stored)."""


def load_config(path: Path | str | None = None) -> dict:
    from config_cache import load_yaml
    cfg = load_yaml(path or CONFIG_PATH) or {}
    for block in ("instrument", "basis", "estimate", "live", "history"):
        if not isinstance(cfg.get(block), dict):
            raise ValueError(f"config/gift_nifty.yaml: missing block {block}")
    return cfg


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _expiry(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


# ── contract ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _rows_named(rows: list[dict], exchange: str, names: set[str], keep) -> tuple[list[dict], list[dict]]:
    """(the rows of ``exchange`` that pass ``keep``, those of them whose name is one of ``names``)."""
    kept = [r for r in rows if str(r.get("exchange") or exchange).upper() == exchange and keep(r)]
    return kept, [r for r in kept if str(r.get("name") or "").strip().upper() in names]


def _not_gift(symbol: str) -> bool:
    return "NIFTY" not in symbol.upper() or "BANK" in symbol.upper()


def _resolve_index(named: list[dict], exchange: str) -> dict:
    """The one GIFT NIFTY index row: refused when a row fails the checks or two different tokens qualify."""
    problems, valid = [], {}
    for r in named:
        symbol, token = str(r.get("tradingsymbol") or ""), _int(r.get("instrument_token"))
        why = ("symbol " + repr(symbol) if _not_gift(symbol)
               else "no instrument token" if not token or token <= 0 else None)
        if why:
            problems.append(f"{symbol or '?'}: {why}")
        else:
            valid[token] = (symbol, r)
    if problems or len(valid) != 1:
        raise GiftMismatch("the GIFT NIFTY index row did not pass the checks ("
                           + ("; ".join(problems[:4]) or f"{len(valid)} different tokens: ambiguous") + ")")
    token, (symbol, row) = next(iter(valid.items()))
    return {"exchange": exchange, "kind": "INDEX", "tradingsymbol": symbol, "instrument_token": token, "expiry": "",
            "name": row.get("name"), "segment": row.get("segment"), "lot_size": None,
            "instrument": f"{exchange}:{symbol}"}


def resolve_contract(rows: list[dict], today: date, cfg: dict) -> dict:
    """GIFT NIFTY from Kite's NSEIX dump rows (owner 5 Nov 2026: read what Kite shows). First the index row: exchange
    + the index segment (INDICES) + one of the index names; only when the dump holds no such row, the near-month future
    (exchange + a future name + type, the nearest expiry on or after ``today``). Every candidate is validated (a GIFT
    NIFTY symbol, a positive token; a future also its segment and expiry). An index row that exists but fails is
    refused, never replaced by the future. GiftMismatch names why nothing qualified (and the names the dump holds)."""
    inst = cfg["instrument"]
    exchange, index, future = str(inst["exchange"]).upper(), inst["index"], inst["future"]
    segment = str(index["segment"]).strip().upper()
    _, index_rows = _rows_named(rows, exchange, {str(n).strip().upper() for n in index.get("names") or []},
                                lambda r: str(r.get("segment") or "").strip().upper() == segment)
    if index_rows:
        return _resolve_index(index_rows, exchange)
    kind = str(future["instrument_type"]).upper()
    names = {str(n).strip().upper() for n in future.get("names") or []}
    of_type, named = _rows_named(rows, exchange, names, lambda r: str(r.get("instrument_type") or "").upper() == kind)
    if not named:
        seen = sorted({str(r.get("name") or "").strip() for r in of_type})[:12]
        raise GiftMismatch(f"no {exchange} {segment} row and no {kind} row named {sorted(names)} in the instrument list "
                           f"(names held: {seen})")
    problems, valid = [], []
    for r in named:
        symbol, seg = str(r.get("tradingsymbol") or ""), str(r.get("segment") or "")
        expiry, token = _expiry(r.get("expiry")), _int(r.get("instrument_token"))
        why = ("segment " + repr(seg) if seg and not seg.upper().startswith(exchange)
               else "symbol " + repr(symbol) if _not_gift(symbol)
               else "no expiry" if expiry is None
               else "no instrument token" if not token or token <= 0 else None)
        if why:
            problems.append(f"{symbol or '?'}: {why}")
        elif expiry >= today:
            valid.append((expiry, symbol, int(token), r))
    if not valid:
        raise GiftMismatch("no unexpired GIFT NIFTY future passed the checks"
                           + (f" ({'; '.join(problems[:4])})" if problems else ""))
    expiry, symbol, token, row = min(valid, key=lambda v: (v[0], v[1]))
    return {"exchange": exchange, "kind": "FUT", "tradingsymbol": symbol, "instrument_token": token,
            "expiry": expiry.isoformat(), "name": row.get("name"), "segment": row.get("segment"),
            "lot_size": _int(row.get("lot_size")), "instrument": f"{exchange}:{symbol}"}


def _int(value):
    try:
        return int(float(value)) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _stamp_time(text: str) -> datetime | None:
    """Kite's quote time ('2026-11-05 08:29:58', IST when it carries no zone); None when unreadable."""
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=IST)


def validate_quote(contract: dict, quote: dict | None, nifty_ltp: float | None, cfg: dict,
                   now: datetime | None = None) -> tuple[float, str | None]:
    """(ltp, quote time ISO) of a GIFT quote that is the contract's; GiftMismatch otherwise (another token, no price,
    an epoch-like timestamp, a quote time older than instrument.max_quote_age_minutes before ``now``, or a price too
    far from NIFTY's last value to be GIFT NIFTY)."""
    q = quote or {}
    token = _int(q.get("instrument_token"))
    if token is not None and token != contract["instrument_token"]:
        raise GiftMismatch(f"quote token {token} is not {contract['tradingsymbol']} ({contract['instrument_token']})")
    ltp = _num(q.get("last_price"))
    if not ltp or ltp <= 0:
        raise GiftMismatch(f"no last price for {contract['tradingsymbol']}")
    stamp = q.get("last_trade_time") or q.get("timestamp")
    stamp_text = str(stamp) if stamp else None
    if stamp_text and stamp_text[:4].isdigit() and int(stamp_text[:4]) < 2000:
        raise GiftMismatch(f"quote time {stamp_text} is not a real trade time")
    age_limit = _num(cfg["instrument"].get("max_quote_age_minutes"))
    moment = _stamp_time(stamp_text) if stamp_text else None
    if now is not None and moment is not None and age_limit is not None \
            and (now - moment).total_seconds() > age_limit * 60:
        raise GiftMismatch(f"quote time {stamp_text} is stale (more than {age_limit:g} min before the read)")
    limit = _num(cfg["instrument"].get("max_gap_vs_nifty_pct"))
    if nifty_ltp and limit is not None and abs(ltp / nifty_ltp - 1) * 100 > limit:
        raise GiftMismatch(f"GIFT price {ltp:g} is {abs(ltp / nifty_ltp - 1) * 100:.1f}% from NIFTY {nifty_ltp:g}: "
                           "not GIFT NIFTY")
    return ltp, stamp_text


# ── session rules (shared.session only) ─────────────────────────────────────────────────────────────────────────────
def target_session(now: datetime, schedule=None) -> date | None:
    """The NSE session whose open a quote at ``now`` estimates: today before today's pre-open (a trading day), else
    the next session after the last one that began. None when the schedule cannot say (fail closed)."""
    sched = schedule or shared.session.load()
    local = now.astimezone(IST)
    begun = shared.session.session_of(local, sched)
    if begun is None:
        return None
    if begun == local.date():
        opens = shared.session.session_open_at(begun, "CM_CAS", sched)
        if opens is not None and local < opens:
            return begun                          # inside today's pre-open: today's open is still ahead
        return shared.session.next_session(begun, schedule=sched)
    return shared.session.next_session(begun, schedule=sched)


def estimate_cutoff(session: date, schedule=None) -> datetime | None:
    """The last moment an estimate of ``session``'s open counts for the score: its continuous open (owner 5 Nov 2026:
    the estimate uses the latest read before the open, so the read inside the pre-open counts)."""
    return shared.session.session_open_at(session, "CM_CAS", schedule or shared.session.load())


def preopen_start(session: date, schedule=None) -> datetime | None:
    """The start of ``session``'s CM pre-open: until then NIFTY's last value is still the previous session's close."""
    sched = schedule or shared.session.load()
    window = sched.window(session, "CM_CAS", "preopen")
    return sched.at(session, window[0]) if window else shared.session.session_open_at(session, "CM_CAS", sched)


def _at(session: date, spec: str, schedule=None) -> datetime | None:
    t = shared.session.resolve_time(spec, session, schedule)
    return datetime.combine(session, t, IST) if t is not None else None


# ── maths ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def implied_open(gift_ltp: float, basis: float, previous_close: float) -> dict:
    """Implied NIFTY open = GIFT now - basis at the previous close; gap % vs that close."""
    opened = gift_ltp - basis
    return {"implied_open": round(opened, 2), "implied_gap_pct": round((opened / previous_close - 1) * 100, 3),
            "implied_gap_points": round(opened - previous_close, 2)}


def score(implied: float, previous_close: float, actual_open: float) -> dict:
    """One scored session: error = implied - actual (points and % of the previous close); direction hit = same sign
    of gap (a flat actual gap counts as a hit only for a flat estimate)."""
    est_gap, act_gap = implied - previous_close, actual_open - previous_close
    sign = lambda x: (x > 0) - (x < 0)   # noqa: E731
    return {"error_points": round(implied - actual_open, 2),
            "error_pct": round((implied - actual_open) / previous_close * 100, 3),
            "actual_gap_pct": round(act_gap / previous_close * 100, 3), "direction_hit": int(sign(est_gap) == sign(act_gap))}


def summarise(rows: list[dict], cfg: dict) -> dict:
    """n sessions, mean absolute error (points, %), direction hit rate, and the label (RESEARCH until proven)."""
    n = len(rows)
    need = int(cfg["estimate"]["proven_after_sessions"])
    out = {"sessions": n, "proven_after_sessions": need, "label": MEASURED if n >= need else RESEARCH,
           "mean_abs_error_points": None, "mean_abs_error_pct": None, "direction_hit_rate": None}
    if n:
        out.update(mean_abs_error_points=round(sum(abs(r["error_points"]) for r in rows) / n, 1),
                   mean_abs_error_pct=round(sum(abs(r["error_pct"]) for r in rows) / n, 3),
                   direction_hit_rate=round(sum(r["direction_hit"] for r in rows) / n, 3))
    return out


def signed_pct(value: float, digits: int = 1) -> str:
    return f"{'+' if value > 0 else '−' if value < 0 else '±'}{abs(value):.{digits}f}%"


def line_text(est: dict) -> str:
    """'GIFT NIFTY implies open ~+0.6% (range +0.3..+0.9%, error ±0.3% from 12 sessions) · RESEARCH'."""
    return f"GIFT NIFTY {short_text(est)} · {est.get('label') or est['summary']['label']}"


def short_text(est: dict) -> str:
    """The strip's words: 'implies open ~+0.6% (range +0.3..+0.9%, error ±0.3% from 12 sessions)'; an approximate basis
    says so first and always shows its (widened) range."""
    gap, summ = est["implied_gap_pct"], est["summary"]
    rng = est.get("range_pct")
    approx = est.get("basis_source") == APPROXIMATE_BASIS
    parts = []
    if rng and (approx or summ["sessions"]):
        parts.append(f"range {signed_pct(rng[0])[:-1]}..{signed_pct(rng[1])}")
    parts.append("not scored yet" if summ["sessions"] == 0
                 else f"error ±{summ['mean_abs_error_pct']:.1f}% from {summ['sessions']} sessions")
    head = "approximate basis from Kite's previous GIFT close, not the NSE close; " if approx else ""
    return f"implies open ~{signed_pct(gap)} ({head}{', '.join(parts)})"


# ── store ────────────────────────────────────────────────────────────────────────────────────────────────────────────
class GiftStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._ready = False
        self._lock = threading.Lock()

    def _conn(self):
        return pooled_connection(self.path, busy_ms=30000, foreign_keys=False)

    def _schema(self, conn) -> None:
        if not self._ready:
            with self._lock:
                conn.executescript(SCHEMA)
                self._ready = True

    def add_quote(self, row: dict) -> None:
        with self._conn() as conn:
            self._schema(conn)
            conn.execute("INSERT OR REPLACE INTO gift_quotes VALUES (?,?,?,?,?,?,?,?,?)",
                         (row["at"], row["target_session"], row["tradingsymbol"], row["instrument_token"], row["expiry"],
                          row["ltp"], row.get("quote_time"), row.get("nifty_ltp"), row.get("nifty_open")))

    def quotes_between(self, start: datetime, end: datetime) -> list[dict]:
        with self._conn() as conn:
            self._schema(conn)
            return [dict(r) for r in conn.execute("SELECT * FROM gift_quotes WHERE at >= ? AND at <= ? ORDER BY at",
                                                  (start.isoformat(), end.isoformat()))]

    def latest(self, target: date | None = None, before: datetime | None = None,
               since: datetime | None = None) -> dict | None:
        q, args = "SELECT * FROM gift_quotes WHERE 1=1", []
        if target is not None:
            q, args = q + " AND target_session = ?", [*args, target.isoformat()]
        if before is not None:
            q, args = q + " AND at < ?", [*args, before.isoformat()]
        if since is not None:
            q, args = q + " AND at >= ?", [*args, since.isoformat()]
        with self._conn() as conn:
            self._schema(conn)
            row = conn.execute(q + " ORDER BY at DESC LIMIT 1", args).fetchone()
        return dict(row) if row else None

    def basis(self, session: date) -> dict | None:
        with self._conn() as conn:
            self._schema(conn)
            row = conn.execute("SELECT * FROM gift_basis WHERE session = ?", (session.isoformat(),)).fetchone()
        return dict(row) if row else None

    def set_basis(self, row: dict) -> None:
        with self._conn() as conn:
            self._schema(conn)
            conn.execute("INSERT OR IGNORE INTO gift_basis VALUES (?,?,?,?,?,?,?)",
                         (row["session"], row["tradingsymbol"], row["gift_at"], row["gift_ltp"], row["nifty_close"],
                          row["basis"], row["recorded_at"]))

    def score_of(self, session: date) -> dict | None:
        with self._conn() as conn:
            self._schema(conn)
            row = conn.execute("SELECT * FROM gift_scores WHERE session = ?", (session.isoformat(),)).fetchone()
        return dict(row) if row else None

    def add_score(self, row: dict) -> None:
        with self._conn() as conn:
            self._schema(conn)
            conn.execute("INSERT OR IGNORE INTO gift_scores VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                         (row["session"], row["estimate_at"], row["implied_open"], row["implied_gap_pct"],
                          row["previous_close"], row["actual_open"], row["actual_gap_pct"], row["error_points"],
                          row["error_pct"], row["direction_hit"], row["scored_at"]))

    def scores(self) -> list[dict]:
        with self._conn() as conn:
            self._schema(conn)
            return [dict(r) for r in conn.execute("SELECT * FROM gift_scores ORDER BY session")]

    def add_slot_score(self, row: dict) -> None:
        """One session's score at one read slot from the history bars (T-2908); a re-run replaces it."""
        cols = ("session", "slot", "status", "reason", "read_at", "gift_ltp", "basis", "basis_at", "implied_open",
                "implied_gap_pct", "previous_close", "actual_open", "actual_gap_pct", "error_points", "error_pct",
                "direction_hit", "scored_at")
        with self._conn() as conn:
            self._schema(conn)
            conn.execute(f"INSERT OR REPLACE INTO gift_slot_scores ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         tuple(row.get(c) for c in cols))

    def slot_scores(self, slot: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM gift_slot_scores", []
        if slot is not None:
            q, args = q + " WHERE slot = ?", [slot]
        with self._conn() as conn:
            self._schema(conn)
            return [dict(r) for r in conn.execute(q + " ORDER BY session, slot", args)]

    def add_read(self, at: datetime, slot: str | None, status: str, detail: str) -> None:
        """Every read's outcome (RECORDED, SKIPPED 'Kite not logged in', REFUSED, ...), so a missing estimate says why."""
        with self._conn() as conn:
            self._schema(conn)
            conn.execute("INSERT OR REPLACE INTO gift_reads VALUES (?,?,?,?)",
                         (at.isoformat(timespec="seconds"), slot, status, detail[:300]))

    def last_read(self) -> dict | None:
        with self._conn() as conn:
            self._schema(conn)
            row = conn.execute("SELECT * FROM gift_reads ORDER BY at DESC LIMIT 1").fetchone()
        return dict(row) if row else None


# ── the service's two operations ─────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Recording:
    status: str                    # RECORDED | REFUSED | SKIPPED | ALREADY_READ | OUTSIDE_WINDOW
    detail: str
    row: dict | None = None
    basis: dict | None = None
    scored: dict | None = None


NOT_LOGGED_IN = "Kite not logged in"
STARTUP = "startup"                # the jobs loop's start-up read: only when no read exists for the coming open
_LOGIN_ERRORS = ("TOKEN_EXPIRED", "UNCONFIGURED")   # market_data.kite KiteError statuses: no usable Kite session


async def record(kite, store: GiftStore, cfg: dict, nifty_instrument: str, now: datetime, schedule=None, *,
                 slot: str | None = None, logged_in: bool = True) -> Recording:
    """One read (the jobs loop's fixed reads, config/batches.yaml loop.gift_nifty): the contract from the NSEIX dump,
    ONE /quote call (GIFT + NIFTY), the checked row stored; then the basis of the previous session (once its close is
    official and before the target's pre-open, while NIFTY's last value is still that close) and the score of today's
    session once it opened. Kite not logged in = SKIPPED 'Kite not logged in' with no Kite call (the loop tries again).
    ``slot`` STARTUP reads only when no quote for the coming open was recorded since the previous session's official
    close. Every outcome is kept (store.add_read)."""
    out = await _record(kite, store, cfg, nifty_instrument, now.astimezone(IST), schedule or shared.session.load(),
                        slot, logged_in)
    store.add_read(now.astimezone(IST), slot, out.status, out.detail)
    return out


async def _record(kite, store, cfg, nifty_instrument, now, sched, slot, logged_in) -> Recording:
    from market_data.kite import KiteError
    target = target_session(now, sched)
    if target is None:
        return Recording("OUTSIDE_WINDOW", "the session schedule cannot say which open this would estimate")
    previous = shared.session.previous_session(target, schedule=sched)
    closed = _at(previous, "INDEX.official_close", sched)
    if slot == STARTUP and closed is not None and (have := store.latest(target, since=closed)) is not None:
        return Recording("ALREADY_READ", f"a GIFT NIFTY read for the {target.isoformat()} open exists ({have['at']})")
    if not logged_in:
        return Recording("SKIPPED", NOT_LOGGED_IN)
    try:
        contract = resolve_contract(await kite.instruments(cfg["instrument"]["exchange"]), now.date(), cfg)
        quotes = await kite.quote([contract["instrument"], nifty_instrument])
    except GiftMismatch as exc:
        return Recording("REFUSED", str(exc))
    except KiteError as exc:
        if getattr(exc, "status", None) in _LOGIN_ERRORS:
            return Recording("SKIPPED", NOT_LOGGED_IN)
        raise
    nifty = quotes.get(nifty_instrument) or {}
    nifty_ltp = _num(nifty.get("last_price"))
    try:
        ltp, stamp = validate_quote(contract, quotes.get(contract["instrument"]), nifty_ltp, cfg, now)
    except GiftMismatch as exc:
        return Recording("REFUSED", str(exc))
    row = {"at": now.isoformat(timespec="seconds"), "target_session": target.isoformat(),
           "tradingsymbol": contract["tradingsymbol"], "instrument_token": contract["instrument_token"],
           "expiry": contract["expiry"], "ltp": ltp, "quote_time": stamp, "nifty_ltp": nifty_ltp,
           "nifty_open": _num((nifty.get("ohlc") or {}).get("open"))}
    store.add_quote(row)
    out = Recording("RECORDED", f"{contract['tradingsymbol']} {ltp:g}", row)
    preopen = preopen_start(target, sched)
    if preopen is None or now < preopen:     # NIFTY's last value is still the previous session's close
        out.basis = take_basis(store, cfg, previous, now, nifty_ltp, sched)
    begun = shared.session.session_of(now, sched)
    if begun is not None and begun == now.date():
        out.scored = take_score(store, begun, now, row["nifty_open"], sched)
    return out


def take_basis(store: GiftStore, cfg: dict, session: date, now: datetime, nifty_close: float | None,
               schedule=None) -> dict | None:
    """The basis of ``session`` once its index close is official (INDEX.official_close): the GIFT quote nearest the
    index close (INDEX.close), within basis.max_minutes_from_close, minus NIFTY's close (its last value then)."""
    if store.basis(session) is not None:
        return store.basis(session)
    close, official = _at(session, "INDEX.close", schedule), _at(session, "INDEX.official_close", schedule)
    if close is None or official is None or now < official or not nifty_close:
        return None
    span = timedelta(minutes=float(cfg["basis"]["max_minutes_from_close"]))
    near = store.quotes_between(close - span, close + span)
    if not near:
        return None
    best = min(near, key=lambda r: abs(datetime.fromisoformat(r["at"]) - close))
    row = {"session": session.isoformat(), "tradingsymbol": best["tradingsymbol"], "gift_at": best["at"],
           "gift_ltp": best["ltp"], "nifty_close": nifty_close, "basis": round(best["ltp"] - nifty_close, 2),
           "recorded_at": now.isoformat(timespec="seconds")}
    store.set_basis(row)
    return row


def take_score(store: GiftStore, session: date, now: datetime, actual_open: float | None, schedule=None) -> dict | None:
    """Score ``session`` (it opened): the last estimate before its pre-open (estimate_at_cutoff) vs NIFTY's actual open
    (the day's open from the quote, read after the open). None when there is nothing to score or it is scored."""
    if store.score_of(session) is not None or not actual_open:
        return store.score_of(session)
    opens = shared.session.session_open_at(session, "CM_CAS", schedule)
    if opens is None or now < opens:
        return None
    est = estimate_at(store, session, estimate_cutoff(session, schedule), schedule)
    if est.get("status") != "OK":
        return None
    row = {"session": session.isoformat(), "estimate_at": est["gift_at"], "implied_open": est["implied_open"],
           "implied_gap_pct": est["implied_gap_pct"], "previous_close": est["previous_close"],
           "actual_open": actual_open, **score(est["implied_open"], est["previous_close"], actual_open),
           "scored_at": now.isoformat(timespec="seconds")}
    store.add_score(row)
    return row


# ── history scoring (T-2908, owner 5 Nov 2026: every session scored, gap-downs included, from GIFT history) ─────────
def bar_time(stamp) -> datetime | None:
    """A Kite candle time ('2026-11-04T15:29:00+0530', a datetime, or a zone-less IST text); None when unreadable."""
    if isinstance(stamp, datetime):
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=IST)
    text = str(stamp or "").strip()
    if len(text) > 5 and text[-5] in "+-" and text[-4:].isdigit():
        text = f"{text[:-2]}:{text[-2:]}"           # +0530 -> +05:30 (Kite's offset has no colon)
    return _stamp_time(text) if text else None


def price_at(bars: list, moment: datetime, max_back_minutes: float, interval_minutes: int = 1) -> tuple[datetime, float] | None:
    """(time, price) of GIFT at ``moment`` from candles: the close of the last bar that had ENDED by ``moment`` (start
    + interval <= moment), never a bar that ends later (no look-ahead); None when that bar is older than
    ``max_back_minutes`` (GIFT not trading then: a session break or a missing bar)."""
    best = None
    span = timedelta(minutes=interval_minutes)
    for bar in bars or []:
        start = bar_time(bar[0])
        close = _num(bar[4]) if len(bar) > 4 else None
        if start is None or not close or close <= 0 or start + span > moment:
            continue
        if best is None or start > best[0]:
            best = (start, close)
    if best is None or (moment - (best[0] + span)).total_seconds() > max_back_minutes * 60:
        return None
    return best[0] + span, best[1]


def read_slots(path: Path | str | None = None) -> dict[str, tuple[str, str]]:
    """{slot: (day, time spec)} of the fixed reads scored daily: the jobs loop's own times (config/batches.yaml
    loop.gift_nifty, the one place they live), read here so the score and the reads never disagree."""
    from config_cache import load_yaml
    loop = ((load_yaml(path or BATCHES_PATH) or {}).get("loop") or {}).get("gift_nifty") or {}
    out = {slot: (day, str(loop[key])) for slot, (day, key) in SLOT_KEYS.items() if loop.get(key)}
    if not out:
        raise ValueError("config/batches.yaml: loop.gift_nifty names no read times")
    return out


def history_basis(bars: list, session: date, nifty_close: float, cfg: dict, schedule=None,
                  basis_spec: str = "INDEX.close") -> dict | None:
    """The basis of ``session`` from GIFT bars: GIFT at the session's index close (INDEX.close, the same time the live
    basis read targets; the study compares other ``basis_spec`` times) minus NIFTY's close; None when no bar ended
    within basis.max_minutes_from_close of it."""
    close = _at(session, basis_spec, schedule)
    if close is None or not nifty_close:
        return None
    got = price_at(bars, close, float(cfg["basis"]["max_minutes_from_close"]))
    if got is None:
        return None
    return {"session": session.isoformat(), "gift_at": got[0].isoformat(timespec="seconds"), "gift_ltp": got[1],
            "nifty_close": nifty_close, "basis": round(got[1] - nifty_close, 2)}


def score_history(bars: list, previous: date, session: date, nifty_close: float | None, nifty_open: float | None,
                  cfg: dict, slots: dict[str, tuple[str, str]], schedule=None, now: datetime | None = None,
                  basis_spec: str = "INDEX.close") -> dict:
    """Every read slot of ``session`` scored from GIFT bars (the same implied_open / score as the live scorer): basis at
    ``previous``'s index close, GIFT at each slot's time (before ``session``'s open), vs NIFTY's actual open. Up, down
    and flat gaps are scored alike; a slot that cannot be scored is UNSCORED with its reason (never dropped)."""
    sched = schedule or shared.session.load()
    stamp = (now or datetime.now(IST)).astimezone(IST).isoformat(timespec="seconds")
    base = {"session": session.isoformat(), "scored_at": stamp}
    basis = history_basis(bars, previous, nifty_close, cfg, sched, basis_spec) if nifty_close else None
    cutoff = estimate_cutoff(session, sched)
    max_back = float(cfg["history"]["max_bar_age_minutes"])
    rows = []
    for slot, (which, spec) in slots.items():
        row = {**base, "slot": slot, "status": UNSCORED}
        moment = _at(previous if which == "previous" else session, spec, sched)
        if not nifty_close or not nifty_open:
            row["reason"] = f"no NIFTY {'close of ' + previous.isoformat() if not nifty_close else 'open'} held"
        elif basis is None:
            row["reason"] = f"no GIFT NIFTY bar at the {previous.isoformat()} NSE close (basis unknown)"
        elif moment is None or cutoff is None or moment > cutoff:
            row["reason"] = f"read time {spec} is not before the {session.isoformat()} open"
        elif (got := price_at(bars, moment, max_back)) is None:
            row["reason"] = f"no GIFT NIFTY bar near {moment:%Y-%m-%d %H:%M} IST"
        else:
            est = implied_open(got[1], basis["basis"], nifty_close)
            row.update(status=SCORED, read_at=got[0].isoformat(timespec="seconds"), gift_ltp=got[1],
                       basis=basis["basis"], basis_at=basis["gift_at"], implied_open=est["implied_open"],
                       implied_gap_pct=est["implied_gap_pct"], previous_close=nifty_close, actual_open=nifty_open,
                       **score(est["implied_open"], nifty_close, nifty_open))
        rows.append(row)
    return {"basis": basis, "rows": rows}


def _day_bars(candles: list) -> dict[date, tuple[float | None, float | None]]:
    out = {}
    for c in candles or []:
        moment = bar_time(c[0]) if c else None
        if moment is not None and len(c) > 4:
            out[moment.astimezone(IST).date()] = (_num(c[1]), _num(c[4]))
    return out


async def score_session(kite, store: GiftStore, cfg: dict, nifty_token: int, session: date, now: datetime,
                        schedule=None, *, logged_in: bool = True) -> dict:
    """T-2908: the daily score of ``session`` from Kite history (the jobs after-close chain): ONE read-only minute
    request for GIFT NIFTY from the previous session's index close to this session's close, ONE day request for NIFTY
    (previous close, this open); every read slot scored (store.add_slot_score, UNSCORED with the reason when it cannot
    be); the basis of both sessions recorded from the bars when the live read missed it. Never an order."""
    from market_data.kite import KiteError
    sched = schedule or shared.session.load()
    now = now.astimezone(IST)
    if sched.is_trading_day(session) is not True:
        return {"status": "NOT_A_SESSION", "detail": f"{session.isoformat()} is not a verified NSE session"}
    opens = shared.session.session_open_at(session, "CM_CAS", sched)
    if opens is None or now < opens:
        return {"status": "NOT_OPENED", "detail": f"the {session.isoformat()} open has not happened yet"}
    if not logged_in:
        return {"status": "SKIPPED", "detail": NOT_LOGGED_IN}
    previous = shared.session.previous_session(session, schedule=sched)
    margin = timedelta(minutes=float(cfg["history"]["margin_minutes"]))
    start = _at(previous, "INDEX.close", sched) - margin
    end = min(now, _at(session, "INDEX.close", sched) + margin)
    try:
        contract = resolve_contract(await kite.instruments(cfg["instrument"]["exchange"]), now.date(), cfg)
        bars = await kite.historical(contract["instrument_token"], "minute", start, end, oi=False)
        days = _day_bars(await kite.historical(nifty_token, "day", datetime.combine(previous, datetime.min.time(), IST),
                                               datetime.combine(session, datetime.max.time().replace(microsecond=0), IST),
                                               oi=False))
    except GiftMismatch as exc:
        return {"status": "REFUSED", "detail": str(exc)}
    except KiteError as exc:
        if getattr(exc, "status", None) in _LOGIN_ERRORS:
            return {"status": "SKIPPED", "detail": NOT_LOGGED_IN}
        raise
    nifty_close = (days.get(previous) or (None, None))[1]
    nifty_open = (days.get(session) or (None, None))[0]
    out = score_history(bars, previous, session, nifty_close, nifty_open, cfg, read_slots(), sched, now)
    for row in out["rows"]:
        store.add_slot_score(row)
    stamp = now.isoformat(timespec="seconds")
    for day, basis in ((previous, out["basis"]),
                       (session, history_basis(bars, session, (days.get(session) or (None, None))[1], cfg, sched)
                        if now >= (_at(session, "INDEX.official_close", sched) or now) else None)):
        if basis is not None and store.basis(day) is None:
            store.set_basis({**basis, "tradingsymbol": contract["tradingsymbol"], "recorded_at": stamp})
    scored = [r for r in out["rows"] if r["status"] == SCORED]
    return {"status": "SCORED" if scored else UNSCORED, "session": session.isoformat(), "bars": len(bars),
            "detail": f"{len(scored)} of {len(out['rows'])} reads scored", "rows": out["rows"]}


def gap_side(gap_pct: float, cfg: dict) -> str:
    """UP / DOWN / FLAT of a gap (estimate.flat_gap_pct, the same split the study and the calibration use)."""
    flat = float(cfg["estimate"]["flat_gap_pct"])
    return "UP" if gap_pct >= flat else "DOWN" if gap_pct <= -flat else "FLAT"


def plausible_close(gift_close: float | None, nifty_close: float | None, cfg: dict) -> bool:
    """Kite's GIFT previous close can be GIFT's close only when it lies within estimate.approximate_basis
    .max_close_vs_nifty_pct of NIFTY's official close (live 5 Nov 07:56: 23240 vs 23960.60 after Kite's reset)."""
    if not gift_close or not nifty_close:
        return False
    limit = _num((cfg.get("estimate") or {}).get("approximate_basis", {}).get("max_close_vs_nifty_pct"))
    if limit is None:
        limit = _num(cfg["instrument"].get("max_gap_vs_nifty_pct"))
    return limit is None or abs(gift_close / nifty_close - 1) * 100 <= limit


def approximate_basis(previous: date, live: dict | None, nifty_last: dict | None, cfg: dict) -> dict | None:
    """The labelled fallback basis of ``previous`` (owner 5 Nov 2026), used only when none was recorded at its close:
    GIFT's previous close as Kite reports it (the live quote's ohlc.close) minus NIFTY's official close of ``previous``
    (``nifty_last``: market-data's last-session close {date, close}). None unless both are held, NIFTY's close is of
    ``previous`` and the GIFT close passes the same sanity bound as a quote (instrument.max_gap_vs_nifty_pct)."""
    value = (live or {}).get("live") or {}
    gift_close, nifty_close = _num(value.get("kite_previous_close")), _num((nifty_last or {}).get("close"))
    if not gift_close or not nifty_close or not value.get("tradingsymbol") \
            or str((nifty_last or {}).get("date") or "") != previous.isoformat():
        return None
    if not plausible_close(gift_close, nifty_close, cfg):
        return None
    return {"session": previous.isoformat(), "tradingsymbol": value["tradingsymbol"], "gift_at": None,
            "gift_ltp": gift_close, "nifty_close": nifty_close, "basis": round(gift_close - nifty_close, 2),
            "basis_source": APPROXIMATE_BASIS}


def estimate_at(store: GiftStore, target: date, before: datetime | None, schedule=None,
                max_age: timedelta | None = None, fallback: dict | None = None) -> dict:
    """The estimate of ``target``'s open from the latest quote before ``before``: status OK with the figures, or a
    status with its reason (NO_QUOTE, NO_BASIS, ROLLED, STALE). ``fallback`` (approximate_basis) answers only when no
    basis was recorded for the previous session; the scorer never passes one."""
    previous = shared.session.previous_session(target, schedule=schedule)
    quote = store.latest(target, before)
    if quote is None:
        return {"status": "NO_QUOTE", "reason": f"no GIFT NIFTY quote recorded for the {target.isoformat()} open"}
    basis = store.basis(previous)
    if basis is not None:
        basis = {**basis, "basis_source": RECORDED_BASIS}
    elif fallback is not None and fallback.get("session") == previous.isoformat():
        basis = fallback
    if basis is None:
        return {"status": "NO_BASIS", "reason": f"no GIFT price at the {previous.isoformat()} NSE close (basis unknown)"}
    if basis["tradingsymbol"] != quote["tradingsymbol"]:
        return {"status": "ROLLED", "reason": f"GIFT contract rolled ({basis['tradingsymbol']} -> "
                                              f"{quote['tradingsymbol']}) since the basis: no like-for-like estimate"}
    at = datetime.fromisoformat(quote["at"])
    if max_age is not None and before is not None and before - at > max_age:
        return {"status": "STALE", "reason": f"last GIFT NIFTY quote {at:%H:%M} IST is too old", "gift_at": quote["at"]}
    return {"status": "OK", "target_session": target.isoformat(), "previous_session": previous.isoformat(),
            "gift_at": quote["at"], "gift_ltp": quote["ltp"], "tradingsymbol": quote["tradingsymbol"],
            "basis": basis["basis"], "basis_source": basis["basis_source"], "previous_close": basis["nifty_close"],
            "gift_change_pct": round((quote["ltp"] / basis["gift_ltp"] - 1) * 100, 3),
            **implied_open(quote["ltp"], basis["basis"], basis["nifty_close"])}


def current_estimate(store: GiftStore, cfg: dict, now: datetime, schedule=None, live: dict | None = None,
                     nifty_last: dict | None = None) -> dict:
    """The one estimate every reader shows (strip, Dashboard, Trades): the next open's implied gap with its range and
    the running score, labelled RESEARCH until proven. After the open (in session) it is history: status OPENED.
    With no basis recorded at the previous close, ``live`` (GiftLive.read) + ``nifty_last`` give the approximate basis:
    label '<label> · APPROXIMATE', range widened by estimate.approximate_basis."""
    now = now.astimezone(IST)
    summ = summarise(store.scores(), cfg)
    base = {"label": summ["label"], "summary": summ, "advisory": ADVISORY, "as_of": now.isoformat(timespec="seconds")}
    target = target_session(now, schedule)
    if target is None:
        return {**base, "status": "UNKNOWN_DAY", "reason": "the session schedule cannot say which open is next"}
    max_age = timedelta(minutes=float(cfg["estimate"]["quote_max_age_minutes"]))
    previous = shared.session.previous_session(target, schedule=schedule)
    fallback = approximate_basis(previous, live, nifty_last, cfg) if previous is not None else None
    est = estimate_at(store, target, now + timedelta(seconds=1), schedule, max_age, fallback)
    slot = None
    if est.get("gift_at") and previous is not None:
        slot = slot_of(datetime.fromisoformat(est["gift_at"]), previous, target, read_slots(), schedule)
    if slot is not None:   # T-2908: the daily history score of this read slot, when it holds more sessions
        history = summarise([r for r in store.slot_scores(slot) if r["status"] == SCORED], cfg)
        if history["sessions"] > summ["sessions"]:
            summ = {**history, "source": f"{HISTORY_SOURCE}, {slot} read"}
            base = {**base, "label": summ["label"], "summary": summ}
    out = {**base, **est, "target_session": target.isoformat()}
    if slot is not None:
        out["read_slot"] = slot
    latest = store.latest()
    if latest:   # the strip's GIFT price: the newest recorded quote, with its own time (shown even with no estimate)
        out["last_quote"] = {"at": latest["at"], "ltp": latest["ltp"], "tradingsymbol": latest["tradingsymbol"],
                             "expiry": latest["expiry"]}
    if est["status"] != "OK":
        return out
    mae = summ["mean_abs_error_pct"]
    half = mae if mae is not None and summ["sessions"] >= int(cfg["estimate"]["range_after_sessions"]) else None
    if est["basis_source"] == APPROXIMATE_BASIS:
        wide = cfg["estimate"]["approximate_basis"]
        half = float(wide["range_factor"]) * max(half or 0.0, float(wide["base_range_pct"]))
        out["label"] = f"{summ['label']} · {APPROXIMATE}"
    if half is not None:
        out["range_pct"] = [round(est["implied_gap_pct"] - half, 3), round(est["implied_gap_pct"] + half, 3)]
    calibrated = side_calibrated(est["implied_gap_pct"], slot, cfg)
    if calibrated is not None and est["basis_source"] != APPROXIMATE_BASIS:
        out.update(implied_gap_pct_raw=est["implied_gap_pct"], **calibrated,
                   implied_open=round(est["previous_close"] * (1 + calibrated["implied_gap_pct"] / 100), 2))
    out["line"], out["short_line"] = line_text(out), short_text(out)
    return out


def slot_of(read_at: datetime, previous: date, target: date, slots: dict[str, tuple[str, str]],
            schedule=None) -> str | None:
    """The fixed read slot a quote belongs to: the latest slot whose time is at or before the quote (the morning
    retries fall under the morning read, a start-up read after midnight under the night read)."""
    best = None
    for slot, (which, spec) in slots.items():
        moment = _at(previous if which == "previous" else target, spec, schedule)
        if moment is not None and moment <= read_at.astimezone(IST) and (best is None or moment > best[0]):
            best = (moment, slot)
    if best is None:
        return "night" if "night" in slots else None
    return best[1]


def side_calibrated(gap_pct: float, slot: str | None, cfg: dict) -> dict | None:
    """T-2908: the per-side bias and band measured by the GIFT gap study (estimate.side_calibration; null =
    UNCALIBRATED, nothing changes). The estimate shown = the implied gap - the side's median error at that read slot;
    the band = [shown - error p90, shown - error p10] (the study's 80 % band of the error after the bias)."""
    cal = (cfg.get("estimate") or {}).get("side_calibration")
    if not isinstance(cal, dict) or slot is None:
        return None
    side = gap_side(gap_pct, cfg)
    cell = ((cal.get("slots") or {}).get(slot) or {}).get(side)
    if not isinstance(cell, dict):
        return None
    bias, p10, p90 = (_num(cell.get(k)) for k in ("bias_pct", "error_p10_pct", "error_p90_pct"))
    if bias is None or p10 is None or p90 is None:
        return None
    shown = round(gap_pct - bias, 3)
    return {"implied_gap_pct": shown, "range_pct": [round(shown - p90, 3), round(shown - p10, 3)],
            "side": side, "calibration": {"slot": slot, "side": side, "bias_pct": bias, "study": cal.get("study")}}


# ── the strip's live value (owner 5 Nov 2026: GIFT NIFTY updates live like the other indices, all hours it trades) ──
def close_reference(store: GiftStore, cfg: dict, now: datetime, schedule=None) -> dict | None:
    """GIFT's price at the last NSE close that has passed (the basis read nearest INDEX.close): the session's basis
    row, else the stored quote nearest that close within basis.max_minutes_from_close. None when none was read."""
    sched = schedule or shared.session.load()
    local = now.astimezone(IST)
    session = shared.session.session_of(local, sched)
    if session is None:
        return None
    close = _at(session, "INDEX.close", sched)
    if close is None or local < close:
        session = shared.session.previous_session(session, schedule=sched)
        close = _at(session, "INDEX.close", sched)
    if close is None:
        return None
    basis = store.basis(session)
    if basis is not None:
        return {"session": session.isoformat(), "gift_at": basis["gift_at"], "gift_ltp": basis["gift_ltp"]}
    span = timedelta(minutes=float(cfg["basis"]["max_minutes_from_close"]))
    near = store.quotes_between(close - span, close + span)
    if not near:
        return None
    best = min(near, key=lambda r: abs(datetime.fromisoformat(r["at"]) - close))
    return {"session": session.isoformat(), "gift_at": best["at"], "gift_ltp": best["ltp"]}


def live_view(quote: dict, contract: dict, reference: dict | None, cfg: dict, read_at: datetime) -> dict:
    """The strip's GIFT row from one live quote: price, change since the last NSE close (GIFT then, ``reference``) or,
    with no read at that close, Kite's own change vs its previous close (``reference`` says which), its quote time and
    LIVE / STALE (quote time older than instrument.max_quote_age_minutes: outside NSE IX hours)."""
    ltp = float(quote["last_price"])
    stamp = quote.get("last_trade_time") or quote.get("timestamp")
    moment = _stamp_time(str(stamp)) if stamp else None
    if reference is not None:
        ref, kind = float(reference["gift_ltp"]), "NSE_CLOSE"
    else:
        ref, kind = _num((quote.get("ohlc") or {}).get("close")), "KITE_PREVIOUS_CLOSE"
    limit = float(cfg["instrument"]["max_quote_age_minutes"])
    age = (read_at - moment).total_seconds() if moment is not None else None
    change = round(ltp - ref, 2) if ref else None
    return {"ltp": ltp, "tradingsymbol": contract["tradingsymbol"], "kind": contract.get("kind"),
            "change": change, "change_pct": round(change / ref * 100, 2) if change is not None else None,
            "reference": kind if ref else None, "reference_price": ref,
            "kite_previous_close": _num((quote.get("ohlc") or {}).get("close")),
            "reference_at": reference["gift_at"] if reference is not None else None,
            "quote_time": moment.isoformat(timespec="seconds") if moment else None,
            "age_seconds": round(age) if age is not None else None,
            "state": "LIVE" if age is not None and age <= limit * 60 else "STALE",
            "read_at": read_at.isoformat(timespec="seconds")}


class GiftLive:
    """The live GIFT NIFTY value for the strip: at most ONE read-only Kite /quote (GIFT + NIFTY, through the shared
    client and limiter) per ``live.refresh_seconds``, started by a reader (the index poll) in the background, so a
    reader never waits on Kite except for the very first value. The contract is resolved from the NSEIX dump once per
    day (the same rule and refusals as the fixed reads). A failed or refused read keeps the last good value (its own
    time and state say how old) and reports why."""

    def __init__(self, kite, store: GiftStore, nifty_instrument: str, clock=None):
        self.kite, self.store, self.nifty = kite, store, nifty_instrument
        self.clock = clock or (lambda: datetime.now(IST))
        self.value: dict | None = None
        self.error: str | None = None
        self._contract: tuple[date, dict] | None = None
        self._tried = -math.inf
        self._task = None

    async def _refresh(self, cfg: dict) -> None:
        from market_data.kite import KiteError
        now = self.clock().astimezone(IST)
        try:
            if self._contract is None or self._contract[0] != now.date():
                rows = await self.kite.instruments(cfg["instrument"]["exchange"])
                self._contract = (now.date(), resolve_contract(rows, now.date(), cfg))
            contract = self._contract[1]
            quotes = await self.kite.quote([contract["instrument"], self.nifty])
            quote = quotes.get(contract["instrument"])
            validate_quote(contract, quote, _num((quotes.get(self.nifty) or {}).get("last_price")), cfg)
            reference = await asyncio.to_thread(close_reference, self.store, cfg, now)
            self.value, self.error = live_view(quote, contract, reference, cfg, now), None
        except (GiftMismatch, KiteError) as exc:
            self.error = str(exc)[:200]
        except Exception as exc:  # noqa: BLE001 - reported as live_error on every read, never raised into the index list
            self.error = f"{type(exc).__name__}: {exc}"[:200]

    async def read(self, cfg: dict, wait: float = 2.0) -> dict:
        """{"live": the last good value or None, "live_error": why the last read failed or None}."""
        mono = asyncio.get_running_loop().time()
        every = float(cfg["live"]["refresh_seconds"])
        running = self._task is not None and not self._task.done()
        if not running and mono - self._tried >= every:
            self._tried = mono
            self._task = asyncio.ensure_future(self._refresh(cfg))
            running = True
        if running and self.value is None and wait > 0:
            await asyncio.wait({self._task}, timeout=wait)
        return {"live": self.value, "live_error": self.error}


def store_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / "gift_nifty.sqlite3"


def status_view(store: GiftStore, cfg: dict, now: datetime, last: Recording | None,
                live: dict | None = None, nifty_last: dict | None = None) -> dict[str, Any]:
    """The route's answer: the estimate, the strip's live value (``live``: GiftLive.read) and the last recording's
    outcome (why nothing is shown, in words). ``nifty_last``: NIFTY's last-session close for the approximate basis."""
    value = (live or {}).get("live")
    if isinstance(value, dict) and value.get("reference") == "KITE_PREVIOUS_CLOSE"             and _num((nifty_last or {}).get("close"))             and not plausible_close(_num(value.get("reference_price")), _num((nifty_last or {}).get("close")), cfg):
        # 5 Nov 07:56: Kite's GIFT previous close after its reset was not GIFT's close; no change is shown from it
        live = {**live, "live": {**value, "change": None, "change_pct": None, "reference": None,
                                 "reference_reason": "Kite's GIFT previous close is not GIFT's close (too far from NIFTY's close)"}}
    out = {**current_estimate(store, cfg, now, live=live, nifty_last=nifty_last), **(live or {})}
    if last is not None:
        out["last_recording"] = {"status": last.status, "detail": last.detail}
    elif (kept := store.last_read()) is not None:    # after a restart: the last read kept in the store
        out["last_recording"] = {"status": kept["status"], "detail": kept["detail"], "at": kept["at"],
                                 "slot": kept["slot"]}
    return out


__all__ = ["HISTORY_SOURCE", "SCORED", "UNSCORED", "bar_time", "gap_side", "history_basis", "price_at", "read_slots",
           "score_history", "score_session", "side_calibrated", "slot_of", "APPROXIMATE_BASIS", "RECORDED_BASIS", "approximate_basis", "plausible_close", "GiftLive", "GiftMismatch", "GiftStore", "NOT_LOGGED_IN", "close_reference", "live_view", "Recording", "STARTUP", "current_estimate", "estimate_at",
           "estimate_cutoff", "implied_open", "line_text", "load_config", "preopen_start", "record", "resolve_contract", "score", "status_view",
           "store_path", "summarise", "take_basis", "take_score", "target_session", "validate_quote"]
