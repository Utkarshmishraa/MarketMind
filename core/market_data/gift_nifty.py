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
- No basis recorded at the previous close: the live estimate (never the scorer) takes the recorded GIFT quote nearest
  that close (near_close_basis). T-2912 (5 Nov 2026): Kite's GIFT 'previous close' (ohlc.close) is never a basis nor
  the strip's change reference: it changed through one day (23,950 at night, 23,240 after Kite's morning reset, 24,374
  at noon), so it is not GIFT's close of any one session. With no recorded GIFT price at the close: NO_BASIS.
- Scorer: after a session S opened, the latest estimate made before S's open is compared with NIFTY's actual open of
  S (error in points and %, direction hit). ``summary`` = n sessions, mean absolute error, direction hit rate.
- Hours (T-2786): GIFT NIFTY's own trading hours (config hours: measured from Kite minute history, NSE IX circular cited) say OPEN or CLOSED; between
  its sessions the live value is CLOSED with 'GIFT closed until 06:30' and no live Kite call is made once the last
  price after the close is held.
NSE session times come only from shared.session (the one session owner); IST throughout.
"""
from __future__ import annotations

import asyncio
import math
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import shared.session
from shared.contracts.session_date import IST   # the one IST zone
from shared.observability.sqlite_pool import pooled_connection

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "gift_nifty.yaml"
RESEARCH, MEASURED = "RESEARCH", "MEASURED"
ADVISORY = "Estimate from GIFT NIFTY (NSE IX); advisory only, never an order"
RECORDED_BASIS = "NSE_CLOSE (GIFT read at the NSE close)"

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
"""


class GiftMismatch(ValueError):
    """The dump row or the quote is not the GIFT NIFTY contract (refused, never stored)."""


def load_config(path: Path | str | None = None) -> dict:
    from config_cache import load_yaml
    cfg = load_yaml(path or CONFIG_PATH) or {}
    for block in ("instrument", "basis", "estimate", "live", "hours"):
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


# ── GIFT NIFTY's own hours (T-2786: NSE IX circular NSEIFSC/TRADE/2295, config hours) ─────────────────────────────
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _hhmm(text) -> time:
    hh, mm = str(text).strip().split(":")
    return time(int(hh), int(mm))


def _gift_windows(day: date, cfg: dict):
    """(name, open, close, settles) of every GIFT session that starts on ``day`` (hours.weekdays), IST datetimes."""
    hours = cfg["hours"]
    if day.weekday() not in {int(d) for d in hours.get("weekdays") or []}:
        return []
    out = []
    for sess in hours.get("sessions") or []:
        opens, closes = _hhmm(sess["open"]), _hhmm(sess["close"])
        start = datetime.combine(day, opens, IST)
        end = datetime.combine(day + timedelta(days=1) if closes <= opens else day, closes, IST)
        settle = end
        if sess.get("settles"):
            settles = _hhmm(sess["settles"])
            settle = datetime.combine(end.date() if settles >= closes else end.date() + timedelta(days=1), settles, IST)
        out.append((str(sess.get("name") or ""), start, end, settle))
    return out


def gift_hours(now: datetime, cfg: dict) -> dict:
    """GIFT NIFTY's trading state at ``now`` from its own hours: {"state": OPEN | CLOSED, "session", "next_open",
    "last_close", "settles" (the last moment the price can still change after that close), "text"} where a CLOSED text
    reads 'GIFT closed until 06:30' (with the weekday when the next open is not today or tomorrow)."""
    local = now.astimezone(IST)
    windows = sorted((w for k in range(-2, 9) for w in _gift_windows(local.date() + timedelta(days=k), cfg)),
                     key=lambda w: w[1])
    for name, start, end, settle in windows:
        if start <= local < end:
            return {"state": "OPEN", "session": name, "closes": end.isoformat(timespec="minutes"), "next_open": None,
                    "last_close": None, "settles": None, "text": f"GIFT open until {end:%H:%M} IST"}
    ahead = [w for w in windows if w[1] > local]
    past = [w for w in windows if w[2] <= local]
    nxt, last = (ahead[0] if ahead else None), (past[-1] if past else None)
    out = {"state": "CLOSED", "session": None, "closes": None,
           "next_open": nxt[1].isoformat(timespec="minutes") if nxt else None,
           "last_close": last[2].isoformat(timespec="minutes") if last else None,
           "settles": last[3].isoformat(timespec="minutes") if last else None}
    if nxt is None:
        out["text"] = "GIFT closed"
    else:
        soon = (nxt[1].date() - local.date()).days <= 1
        out["text"] = f"GIFT closed until {'' if soon else _DAYS[nxt[1].weekday()] + ' '}{nxt[1]:%H:%M}"
    return out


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
    """The strip's words: 'implies open ~+0.6% (range +0.3..+0.9%, error ±0.3% from 12 sessions)'."""
    gap, summ = est["implied_gap_pct"], est["summary"]
    rng = est.get("range_pct")
    parts = []
    if rng and summ["sessions"]:
        parts.append(f"range {signed_pct(rng[0])[:-1]}..{signed_pct(rng[1])}")
    parts.append("not scored yet" if summ["sessions"] == 0
                 else f"error ±{summ['mean_abs_error_pct']:.1f}% from {summ['sessions']} sessions")
    return f"implies open ~{signed_pct(gap)} ({', '.join(parts)})"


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

    def quote_at(self, at: str | None) -> dict | None:
        """The stored quote taken at ``at`` (a basis row's gift_at), or None."""
        if not at:
            return None
        with self._conn() as conn:
            self._schema(conn)
            row = conn.execute("SELECT * FROM gift_quotes WHERE at = ?", (at,)).fetchone()
        return dict(row) if row else None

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


def plausible_close(gift_close: float | None, nifty_close: float | None, cfg: dict) -> bool:
    """A GIFT price at the NSE close can give a basis only when it lies within basis.max_close_vs_nifty_pct of NIFTY's
    official close (the GIFT-NIFTY basis is normally tens of points)."""
    if not gift_close or not nifty_close:
        return False
    limit = _num(cfg["basis"].get("max_close_vs_nifty_pct"))
    if limit is None:
        limit = _num(cfg["instrument"].get("max_gap_vs_nifty_pct"))
    return limit is None or abs(gift_close / nifty_close - 1) * 100 <= limit


NEAR_CLOSE_BASIS = "GIFT_QUOTE_NEAR_NSE_CLOSE (a recorded GIFT quote within basis.max_minutes_from_close of the close)"


def near_close_basis(store: "GiftStore", cfg: dict, now: datetime, previous: date, nifty_last: dict | None,
                     schedule=None) -> dict | None:
    """Live 5 Nov 15:51: no basis row was stored for the 5 Nov close (the basis read did not run), so the estimate fell
    back to Kite's GIFT previous close (24,374, a stale value) and said +0.86% where the recorded 15:25 GIFT quote
    (24,584.50) against NIFTY's close 24,536.60 gives about +0.06%. A recorded GIFT quote nearest the previous NSE close
    (close_reference: within basis.max_minutes_from_close) is the basis when no basis row was stored (T-2912: Kite's
    previous close never is). None unless NIFTY's official close of ``previous`` is held and the quote passes
    plausible_close."""
    ref = close_reference(store, cfg, now, schedule)
    nifty_close = _num((nifty_last or {}).get("close"))
    if not ref or ref.get("session") != previous.isoformat() or not nifty_close             or str((nifty_last or {}).get("date") or "") != previous.isoformat():
        return None
    gift_close = _num(ref.get("gift_ltp"))
    if not plausible_close(gift_close, nifty_close, cfg):
        return None
    return {"session": previous.isoformat(), "tradingsymbol": ref.get("tradingsymbol"),
            "instrument_token": ref.get("instrument_token"), "gift_at": ref.get("gift_at"), "gift_ltp": gift_close,
            "nifty_close": nifty_close, "basis": round(gift_close - nifty_close, 2), "basis_source": NEAR_CLOSE_BASIS}


def rolled_since(store: GiftStore, basis: dict, quote: dict) -> str | None:
    """Why the quote is not like-for-like with the basis, or None. T-2910 (5 Nov 2026): Kite's GIFT NIFTY INDEX row
    (the contract read first; the 5 Nov NSEIX dump holds only it, token 291849, no futures) keeps the tradingsymbol
    'GIFT NIFTY' for ever, so a symbol compare alone never fires for it. The check is the instrument itself: another
    tradingsymbol (the near-month FUT fallback: a roll to the next expiry) or another instrument_token (Kite re-mapped
    the row: the forum-reported MCXSILVDEX answer, or a re-listed index). A roll inside the index row (its value moving
    to the next futures expiry) is invisible in both; it is measured as a basis jump by the GIFT gap study (T-2908)
    from history, never guessed here."""
    if basis.get("tradingsymbol") and basis["tradingsymbol"] != quote["tradingsymbol"]:
        return (f"GIFT contract rolled ({basis['tradingsymbol']} -> {quote['tradingsymbol']}) since the basis: "
                "no like-for-like estimate")
    token = basis.get("instrument_token")
    if token is None:
        token = (store.quote_at(basis.get("gift_at")) or {}).get("instrument_token")
    now_token = quote.get("instrument_token")
    if token is not None and now_token is not None and int(token) != int(now_token):
        return (f"GIFT instrument changed (token {int(token)} -> {int(now_token)}) since the basis: "
                "no like-for-like estimate")
    return None


def estimate_at(store: GiftStore, target: date, before: datetime | None, schedule=None,
                max_age: timedelta | None = None, fallback: dict | None = None) -> dict:
    """The estimate of ``target``'s open from the latest quote before ``before``: status OK with the figures, or a
    status with its reason (NO_QUOTE, NO_BASIS, ROLLED, STALE). ``fallback`` (near_close_basis) answers only when no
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
    rolled = rolled_since(store, basis, quote)
    if rolled:
        return {"status": "ROLLED", "reason": rolled}
    at = datetime.fromisoformat(quote["at"])
    if max_age is not None and before is not None and before - at > max_age:
        return {"status": "STALE", "reason": f"last GIFT NIFTY quote {at:%H:%M} IST is too old", "gift_at": quote["at"]}
    return {"status": "OK", "target_session": target.isoformat(), "previous_session": previous.isoformat(),
            "gift_at": quote["at"], "gift_ltp": quote["ltp"], "tradingsymbol": quote["tradingsymbol"],
            "basis": basis["basis"], "basis_source": basis["basis_source"], "previous_close": basis["nifty_close"],
            "gift_change_pct": round((quote["ltp"] / basis["gift_ltp"] - 1) * 100, 3),
            **implied_open(quote["ltp"], basis["basis"], basis["nifty_close"])}


def current_estimate(store: GiftStore, cfg: dict, now: datetime, schedule=None, nifty_last: dict | None = None) -> dict:
    """The one estimate every reader shows (strip, Dashboard, Trades): the next open's implied gap with its range and
    the running score, labelled RESEARCH until proven. After the open (in session) it is history: status OPENED.
    With no basis row for the previous close, ``nifty_last`` (NIFTY's last-session close) and the recorded GIFT quote
    nearest that close give the basis (near_close_basis); nothing else does (T-2912)."""
    now = now.astimezone(IST)
    summ = summarise(store.scores(), cfg)
    base = {"label": summ["label"], "summary": summ, "advisory": ADVISORY, "as_of": now.isoformat(timespec="seconds")}
    target = target_session(now, schedule)
    if target is None:
        return {**base, "status": "UNKNOWN_DAY", "reason": "the session schedule cannot say which open is next"}
    max_age = timedelta(minutes=float(cfg["estimate"]["quote_max_age_minutes"]))
    previous = shared.session.previous_session(target, schedule=schedule)
    fallback = near_close_basis(store, cfg, now, previous, nifty_last, schedule) if previous is not None else None
    est = estimate_at(store, target, now + timedelta(seconds=1), schedule, max_age, fallback)
    out = {**base, **est, "target_session": target.isoformat()}
    latest = store.latest()
    if latest:   # the strip's GIFT price: the newest recorded quote, with its own time (shown even with no estimate)
        out["last_quote"] = {"at": latest["at"], "ltp": latest["ltp"], "tradingsymbol": latest["tradingsymbol"],
                             "expiry": latest["expiry"]}
    if est["status"] != "OK":
        return out
    mae = summ["mean_abs_error_pct"]
    half = mae if mae is not None and summ["sessions"] >= int(cfg["estimate"]["range_after_sessions"]) else None
    if half is not None:
        out["range_pct"] = [round(est["implied_gap_pct"] - half, 3), round(est["implied_gap_pct"] + half, 3)]
    out["line"], out["short_line"] = line_text(out), short_text(out)
    return out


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
        quote = store.quote_at(basis["gift_at"]) or {}
        return {"session": session.isoformat(), "gift_at": basis["gift_at"], "gift_ltp": basis["gift_ltp"],
                "tradingsymbol": basis["tradingsymbol"], "instrument_token": quote.get("instrument_token")}
    span = timedelta(minutes=float(cfg["basis"]["max_minutes_from_close"]))
    near = store.quotes_between(close - span, close + span)
    if not near:
        return None
    best = min(near, key=lambda r: abs(datetime.fromisoformat(r["at"]) - close))
    return {"session": session.isoformat(), "gift_at": best["at"], "gift_ltp": best["ltp"],
            "tradingsymbol": best["tradingsymbol"], "instrument_token": best.get("instrument_token")}


NO_CLOSE_READ = "no GIFT NIFTY read at the last NSE close: change not known"


def live_view(quote: dict, contract: dict, reference: dict | None, cfg: dict, read_at: datetime) -> dict:
    """The strip's GIFT row from one live quote: price, change since the last NSE close (GIFT then, ``reference``; with
    no GIFT read at that close no change, the reason in ``reference_reason``: T-2912, Kite's previous close is never
    the reference), its quote time and LIVE / STALE (quote time older than instrument.max_quote_age_minutes), or CLOSED
    with ``closed_text`` ('GIFT closed until 06:30') outside GIFT's own hours (T-2786)."""
    hours = gift_hours(read_at, cfg)
    ltp = float(quote["last_price"])
    stamp = quote.get("last_trade_time") or quote.get("timestamp")
    moment = _stamp_time(str(stamp)) if stamp else None
    ref = float(reference["gift_ltp"]) if reference is not None else None
    limit = float(cfg["instrument"]["max_quote_age_minutes"])
    age = (read_at - moment).total_seconds() if moment is not None else None
    change = round(ltp - ref, 2) if ref else None
    return {"ltp": ltp, "tradingsymbol": contract["tradingsymbol"], "kind": contract.get("kind"),
            "change": change, "change_pct": round(change / ref * 100, 2) if change is not None else None,
            "reference": "NSE_CLOSE" if ref else None, "reference_price": ref,
            "reference_reason": None if ref else NO_CLOSE_READ,
            "reference_at": reference["gift_at"] if reference is not None else None,
            "quote_time": moment.isoformat(timespec="seconds") if moment else None,
            "age_seconds": round(age) if age is not None else None,
            "state": "CLOSED" if hours["state"] == "CLOSED" else "LIVE" if age is not None and age <= limit * 60
            else "STALE", "closed_text": hours["text"] if hours["state"] == "CLOSED" else None,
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

    def _settled(self, cfg: dict) -> bool:
        """T-2786: GIFT is closed and the held value was read after its last session settled (the pre-close end):
        its price cannot change until the next open, so no Kite call (the value keeps its read time)."""
        if self.value is None:
            return False
        hours = gift_hours(self.clock(), cfg)
        read_at = datetime.fromisoformat(self.value["read_at"]) if self.value.get("read_at") else None
        return (hours["state"] == "CLOSED" and hours["settles"] is not None and read_at is not None
                and read_at >= datetime.fromisoformat(hours["settles"]))

    async def read(self, cfg: dict, wait: float = 2.0) -> dict:
        """{"live": the last good value or None, "live_error": why the last read failed or None}."""
        mono = asyncio.get_running_loop().time()
        every = float(cfg["live"]["refresh_seconds"])
        running = self._task is not None and not self._task.done()
        if not running and mono - self._tried >= every and not self._settled(cfg):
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
    outcome (why nothing is shown, in words). ``nifty_last``: NIFTY's last-session close for near_close_basis."""
    out = {**current_estimate(store, cfg, now, nifty_last=nifty_last), **(live or {}), "hours": gift_hours(now, cfg)}
    if last is not None:
        out["last_recording"] = {"status": last.status, "detail": last.detail}
    elif (kept := store.last_read()) is not None:    # after a restart: the last read kept in the store
        out["last_recording"] = {"status": kept["status"], "detail": kept["detail"], "at": kept["at"],
                                 "slot": kept["slot"]}
    return out


__all__ = ["NEAR_CLOSE_BASIS", "NO_CLOSE_READ", "RECORDED_BASIS", "near_close_basis", "plausible_close", "GiftLive", "GiftMismatch", "GiftStore", "NOT_LOGGED_IN", "close_reference", "live_view", "Recording", "STARTUP", "current_estimate", "estimate_at",
           "estimate_cutoff", "gift_hours", "implied_open", "line_text", "load_config", "preopen_start", "record", "resolve_contract", "rolled_since", "score", "status_view",
           "store_path", "summarise", "take_basis", "take_score", "target_session", "validate_quote"]
