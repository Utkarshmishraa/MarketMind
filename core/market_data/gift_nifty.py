"""T-2764 (owner 4 Nov 2026): GIFT NIFTY (NSE IX) quotes recorded off-market and the implied NIFTY open they give.

RESEARCH until proven: an estimate of the gap at the next NSE open, scored against every open it estimated; never a
forecast until ``estimate.proven_after_sessions`` sessions are scored with a stated error, never a gate, never an order.

- Contract: the near-month GIFT NIFTY future resolved from Kite's NSEIX instruments dump by exchange + name + type
  (config/gift_nifty.yaml, sources there); no hard-coded token. A row that does not look like GIFT NIFTY (segment,
  type, expiry, symbol) is refused, and every quote is checked against the contract (token, a real timestamp, a price
  near NIFTY): the forum-reported oddity answered "NSEIX:GIFT NIFTY" with another contract.
- Recording: ``record`` makes ONE read-only Kite /quote call (GIFT + NIFTY 50) through the shared client and limiter;
  the jobs loop calls it at its off-market cadence (config/batches.yaml loop.gift_nifty). Rows go to
  ``<market-data cache>/gift_nifty.sqlite3`` (shared.observability.sqlite_pool: WAL + busy_timeout), owned here.
- Basis of session S = GIFT price nearest S's index close (INDEX.close) - NIFTY's close of S (read once the close is
  official, INDEX.official_close). Implied open of the next session = GIFT now - that basis; gap % vs NIFTY's close.
- Scorer: after a session S opened, the last estimate made before S's pre-open is compared with NIFTY's actual open of
  S (error in points and %, direction hit). ``summary`` = n sessions, mean absolute error, direction hit rate.
Session times come only from shared.session (the one session owner); IST throughout.
"""
from __future__ import annotations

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
"""


class GiftMismatch(ValueError):
    """The dump row or the quote is not the GIFT NIFTY contract (refused, never stored)."""


def load_config(path: Path | str | None = None) -> dict:
    from config_cache import load_yaml
    cfg = load_yaml(path or CONFIG_PATH) or {}
    for block in ("instrument", "basis", "estimate"):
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
def resolve_contract(rows: list[dict], today: date, cfg: dict) -> dict:
    """The near-month GIFT NIFTY future from the NSEIX dump rows: exchange + one of the configured names + type, the
    nearest expiry on or after ``today``. Each candidate is validated (segment of that exchange, a NIFTY symbol, a
    positive token); GiftMismatch names why nothing qualified (and the names the dump holds for that type)."""
    inst = cfg["instrument"]
    exchange, kind = str(inst["exchange"]).upper(), str(inst["instrument_type"]).upper()
    names = {str(n).strip().upper() for n in inst.get("names") or []}
    of_type = [r for r in rows if str(r.get("exchange") or exchange).upper() == exchange
               and str(r.get("instrument_type") or "").upper() == kind]
    named = [r for r in of_type if str(r.get("name") or "").strip().upper() in names]
    if not named:
        seen = sorted({str(r.get("name") or "").strip() for r in of_type})[:12]
        raise GiftMismatch(f"no {exchange} {kind} row named {sorted(names)} in the instrument list (names held: {seen})")
    problems, valid = [], []
    for r in named:
        symbol, segment = str(r.get("tradingsymbol") or ""), str(r.get("segment") or "")
        expiry, token = _expiry(r.get("expiry")), _num(_int(r.get("instrument_token")))
        why = ("segment " + repr(segment) if segment and not segment.upper().startswith(exchange)
               else "symbol " + repr(symbol) if "NIFTY" not in symbol.upper() or "BANK" in symbol.upper()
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
    return {"exchange": exchange, "tradingsymbol": symbol, "instrument_token": token, "expiry": expiry.isoformat(),
            "name": row.get("name"), "segment": row.get("segment"), "lot_size": _int(row.get("lot_size")),
            "instrument": f"{exchange}:{symbol}"}


def _int(value):
    try:
        return int(float(value)) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def validate_quote(contract: dict, quote: dict | None, nifty_ltp: float | None, cfg: dict) -> tuple[float, str | None]:
    """(ltp, quote time ISO) of a GIFT quote that is the contract's; GiftMismatch otherwise (another token, no price,
    an epoch-like timestamp, or a price too far from NIFTY's last value to be GIFT NIFTY)."""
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
    """The last moment an estimate of ``session``'s open counts for the score: the start of its CM pre-open."""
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
    return f"GIFT NIFTY {short_text(est)} · {est['summary']['label']}"


def short_text(est: dict) -> str:
    """The strip's words: 'implies open ~+0.6% (range +0.3..+0.9%, error ±0.3% from 12 sessions)'."""
    gap, summ = est["implied_gap_pct"], est["summary"]
    rng = est.get("range_pct")
    if summ["sessions"] == 0:
        tail = "not scored yet"
    elif rng:
        tail = (f"range {signed_pct(rng[0])[:-1]}..{signed_pct(rng[1])}, error ±{summ['mean_abs_error_pct']:.1f}% "
                f"from {summ['sessions']} sessions")
    else:
        tail = f"error ±{summ['mean_abs_error_pct']:.1f}% from {summ['sessions']} sessions"
    return f"implies open ~{signed_pct(gap)} ({tail})"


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

    def latest(self, target: date | None = None, before: datetime | None = None) -> dict | None:
        q, args = "SELECT * FROM gift_quotes WHERE 1=1", []
        if target is not None:
            q, args = q + " AND target_session = ?", [*args, target.isoformat()]
        if before is not None:
            q, args = q + " AND at < ?", [*args, before.isoformat()]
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


# ── the service's two operations ─────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Recording:
    status: str                    # RECORDED | REFUSED | OUTSIDE_WINDOW
    detail: str
    row: dict | None = None
    basis: dict | None = None
    scored: dict | None = None


async def record(kite, store: GiftStore, cfg: dict, nifty_instrument: str, now: datetime, schedule=None) -> Recording:
    """One recording: the contract from the NSEIX dump, ONE /quote call (GIFT + NIFTY), the checked row stored; then the
    basis of the last session once its close is official, and the score of the last session once it opened."""
    sched = schedule or shared.session.load()
    now = now.astimezone(IST)
    target = target_session(now, sched)
    if target is None:
        return Recording("OUTSIDE_WINDOW", "the session schedule cannot say which open this would estimate")
    try:
        contract = resolve_contract(await kite.instruments(cfg["instrument"]["exchange"]), now.date(), cfg)
    except GiftMismatch as exc:
        return Recording("REFUSED", str(exc))
    quotes = await kite.quote([contract["instrument"], nifty_instrument])
    nifty = quotes.get(nifty_instrument) or {}
    nifty_ltp = _num(nifty.get("last_price"))
    try:
        ltp, stamp = validate_quote(contract, quotes.get(contract["instrument"]), nifty_ltp, cfg)
    except GiftMismatch as exc:
        return Recording("REFUSED", str(exc))
    row = {"at": now.isoformat(timespec="seconds"), "target_session": target.isoformat(),
           "tradingsymbol": contract["tradingsymbol"], "instrument_token": contract["instrument_token"],
           "expiry": contract["expiry"], "ltp": ltp, "quote_time": stamp, "nifty_ltp": nifty_ltp,
           "nifty_open": _num((nifty.get("ohlc") or {}).get("open"))}
    store.add_quote(row)
    out = Recording("RECORDED", f"{contract['tradingsymbol']} {ltp:g}", row)
    begun = shared.session.session_of(now, sched)
    if begun is not None and begun == now.date():
        out.basis = take_basis(store, cfg, begun, now, nifty_ltp, sched)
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


def estimate_at(store: GiftStore, target: date, before: datetime | None, schedule=None,
                max_age: timedelta | None = None) -> dict:
    """The estimate of ``target``'s open from the latest quote before ``before``: status OK with the figures, or a
    status with its reason (NO_QUOTE, NO_BASIS, ROLLED, STALE)."""
    previous = shared.session.previous_session(target, schedule=schedule)
    quote = store.latest(target, before)
    if quote is None:
        return {"status": "NO_QUOTE", "reason": f"no GIFT NIFTY quote recorded for the {target.isoformat()} open"}
    basis = store.basis(previous)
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
            "basis": basis["basis"], "previous_close": basis["nifty_close"],
            "gift_change_pct": round((quote["ltp"] / basis["gift_ltp"] - 1) * 100, 3),
            **implied_open(quote["ltp"], basis["basis"], basis["nifty_close"])}


def current_estimate(store: GiftStore, cfg: dict, now: datetime, schedule=None) -> dict:
    """The one estimate every reader shows (strip, Dashboard, Trades): the next open's implied gap with its range and
    the running score, labelled RESEARCH until proven. After the open (in session) it is history: status OPENED."""
    now = now.astimezone(IST)
    summ = summarise(store.scores(), cfg)
    base = {"label": summ["label"], "summary": summ, "advisory": ADVISORY, "as_of": now.isoformat(timespec="seconds")}
    target = target_session(now, schedule)
    if target is None:
        return {**base, "status": "UNKNOWN_DAY", "reason": "the session schedule cannot say which open is next"}
    max_age = timedelta(minutes=float(cfg["estimate"]["quote_max_age_minutes"]))
    est = estimate_at(store, target, now + timedelta(seconds=1), schedule, max_age)
    out = {**base, **est, "target_session": target.isoformat()}
    latest = store.latest()
    if latest:   # the strip's GIFT price: the newest recorded quote, with its own time (shown even with no estimate)
        out["last_quote"] = {"at": latest["at"], "ltp": latest["ltp"], "tradingsymbol": latest["tradingsymbol"],
                             "expiry": latest["expiry"]}
    if est["status"] != "OK":
        return out
    mae = summ["mean_abs_error_pct"]
    if mae is not None and summ["sessions"] >= int(cfg["estimate"]["range_after_sessions"]):
        out["range_pct"] = [round(est["implied_gap_pct"] - mae, 3), round(est["implied_gap_pct"] + mae, 3)]
    out["line"], out["short_line"] = line_text(out), short_text(out)
    return out


def store_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / "gift_nifty.sqlite3"


def status_view(store: GiftStore, cfg: dict, now: datetime, last: Recording | None) -> dict[str, Any]:
    """The route's answer: the estimate plus the last recording's outcome (why nothing is shown, in words)."""
    out = current_estimate(store, cfg, now)
    if last is not None:
        out["last_recording"] = {"status": last.status, "detail": last.detail}
    return out


__all__ = ["GiftMismatch", "GiftStore", "Recording", "current_estimate", "estimate_at", "estimate_cutoff",
           "implied_open", "line_text", "load_config", "record", "resolve_contract", "score", "status_view",
           "store_path", "summarise", "take_basis", "take_score", "target_session", "validate_quote"]
