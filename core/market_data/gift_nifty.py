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
import functools
import json
import math
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import shared.session
from shared.contracts.gift_nifty import (  # T-2908: the maths the gap study shares (one copy, shared.contracts)
    SCORED, UNSCORED, GiftMismatch, _at, _num, _stamp_time, bar_time,
    estimate_cutoff, gap_side, history_basis, implied_open, load_config, preopen_start, price_at, read_slots,
    resolve_contract, score, score_history, target_session, validate_quote)
from shared.contracts.session_date import IST   # the one IST zone
from shared.observability.sqlite_pool import pooled_connection

RESEARCH, MEASURED = "RESEARCH", "MEASURED"
ADVISORY = "Estimate from GIFT NIFTY (NSE IX); advisory only, never an order"
RECORDED_BASIS = "NSE_CLOSE (GIFT read at the NSE close)"
# T-3217: the held-back record of the open's direction per fixed read (the GIFT gap study's raw result, committed as the
# tool wrote it; backtest/studies/results). Counts only: nothing here tunes or gates anything.
HELD_BACK_STUDY = Path(__file__).resolve().parents[1] / "backtest" / "studies" / "results" / "2026-11-07-gift-holdout"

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
HISTORY_SOURCE = "KITE_HISTORY (GIFT NIFTY minute bars)"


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




# ── maths ────────────────────────────────────────────────────────────────────────────────────────────────────────────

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
    if half is not None:
        out["range_pct"] = [round(est["implied_gap_pct"] - half, 3), round(est["implied_gap_pct"] + half, 3)]
    calibrated = side_calibrated(est["implied_gap_pct"], slot, cfg)
    if calibrated is not None:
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


@functools.lru_cache(maxsize=4)
def _study_files(folder: str) -> tuple[dict, dict]:
    """(study.json, result_holdout.json) of a committed study folder, read once per process ({} when unreadable)."""
    def read(name: str) -> dict:
        try:
            body = json.loads((Path(folder) / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return body if isinstance(body, dict) else {}
    return read("study.json"), read("result_holdout.json")


def _hits(cell) -> dict | None:
    """{right, of} from one study cell (n sessions, direction hit rate rounded to 3 places: exact back to a count)."""
    n = (cell or {}).get("n") if isinstance(cell, dict) else None
    rate = _num((cell or {}).get("direction_hit_rate")) if isinstance(cell, dict) else None
    if not isinstance(n, int) or n <= 0 or rate is None:
        return None
    return {"right": int(round(rate * n)), "of": n}


def held_back_record(slot: str | None, side: str | None, folder: Path | str = HELD_BACK_STUDY) -> dict | None:
    """T-3217 (owner 7 Nov 2026: a GIFT-based prediction on the Trades page with its measured record): how often the
    NIFTY open went the way this fixed read pointed, on the sessions the GIFT gap study held back (scored once, after
    the development window): ``all`` reads of the slot and ``this_side`` (reads pointing the same way). None when the
    slot was not studied or the file is missing (no record is invented)."""
    meta, body = _study_files(str(folder))
    table = ((body.get("holdout_tables") or {}).get(slot) or {}) if slot else {}
    every = _hits(table.get("all"))
    if every is None:
        return None
    dev = body.get("development") or []
    return {"slot": slot, "side": side, "all": every,
            "this_side": _hits((table.get("by_implied_side") or {}).get(side)) if side else None,
            "held_back_after": dev[1] if len(dev) == 2 else None, "study": Path(folder).name,
            "ran": meta.get("ran"), "label": body.get("label") or RESEARCH, "note": meta.get("note")}


def with_held_back(out: dict, cfg: dict) -> dict:
    """An OK estimate gains ``gap_side`` (UP / DOWN / FLAT, estimate.flat_gap_pct) and ``held_back``: the record of the
    fixed read it comes from (a live value: the fixed read it follows, ``recorded.read_slot``)."""
    gap = _num(out.get("implied_gap_pct"))
    if out.get("status") != "OK" or gap is None:
        return out
    slot = out.get("read_slot")
    if slot == "live":
        slot = (out.get("recorded") or {}).get("read_slot")
    side = gap_side(gap, cfg)
    return {**out, "gap_side": side, "held_back": held_back_record(slot, side)}


def store_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / "gift_nifty.sqlite3"


def with_live(out: dict) -> dict:
    """Owner 6 Nov 2026 ("why gift nifty is not getting update and so my estimate prediction even though gift is
    open"): before the open the shown estimate follows the strip's LIVE GIFT value (same basis and previous close),
    not only the last fixed read (night 21:30 / morning / pre-open): at 07:46 the live GIFT was -0.53 % while the
    estimate still showed the 21:30 read's -0.82 %. The fixed reads stay the recorded and scored predictions
    (``recorded``); this adds no Kite call (the live value is the strip's one background quote). A calibrated
    estimate (per-slot bias) keeps its recorded read: the calibration belongs to that slot."""
    lv = out.get("live") if isinstance(out.get("live"), dict) else {}
    if (out.get("status") != "OK" or lv.get("state") != "LIVE" or not lv.get("ltp") or not lv.get("quote_time")
            or "implied_gap_pct_raw" in out or out.get("basis") is None or not out.get("previous_close")):
        return out
    if datetime.fromisoformat(lv["quote_time"]) <= datetime.fromisoformat(out["gift_at"]):
        return out
    keep = ("gift_at", "gift_ltp", "implied_open", "implied_gap_pct", "implied_gap_points", "range_pct", "read_slot")
    recorded = {k: out[k] for k in keep if k in out}
    imp = implied_open(float(lv["ltp"]), out["basis"], out["previous_close"])
    new = {**out, **imp, "gift_at": lv["quote_time"], "gift_ltp": lv["ltp"], "read_slot": "live", "recorded": recorded}
    if out.get("range_pct"):
        half = (out["range_pct"][1] - out["range_pct"][0]) / 2
        new["range_pct"] = [round(imp["implied_gap_pct"] - half, 3), round(imp["implied_gap_pct"] + half, 3)]
    new["line"], new["short_line"] = line_text(new), short_text(new)
    return new


def status_view(store: GiftStore, cfg: dict, now: datetime, last: Recording | None,
                live: dict | None = None, nifty_last: dict | None = None) -> dict[str, Any]:
    """The route's answer: the estimate, the strip's live value (``live``: GiftLive.read) and the last recording's
    outcome (why nothing is shown, in words). ``nifty_last``: NIFTY's last-session close for near_close_basis."""
    out = with_held_back(with_live(
        {**current_estimate(store, cfg, now, nifty_last=nifty_last), **(live or {}), "hours": gift_hours(now, cfg)}), cfg)
    if last is not None:
        out["last_recording"] = {"status": last.status, "detail": last.detail}
    elif (kept := store.last_read()) is not None:    # after a restart: the last read kept in the store
        out["last_recording"] = {"status": kept["status"], "detail": kept["detail"], "at": kept["at"],
                                 "slot": kept["slot"]}
    return out


__all__ = ["HISTORY_SOURCE", "SCORED", "UNSCORED", "bar_time", "gap_side", "history_basis", "price_at", "read_slots",
           "score_history", "score_session", "side_calibrated", "slot_of", "NEAR_CLOSE_BASIS", "NO_CLOSE_READ", "RECORDED_BASIS", "near_close_basis", "plausible_close", "GiftLive", "GiftMismatch", "GiftStore", "held_back_record", "with_held_back", "NOT_LOGGED_IN", "close_reference", "live_view", "Recording", "STARTUP", "current_estimate", "estimate_at",
           "estimate_cutoff", "gift_hours", "implied_open", "line_text", "load_config", "preopen_start", "record", "resolve_contract", "rolled_since", "score", "status_view",
           "store_path", "summarise", "take_basis", "take_score", "target_session", "validate_quote"]
