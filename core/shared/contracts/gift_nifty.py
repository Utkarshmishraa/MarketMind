"""The GIFT NIFTY (NSE IX) open-estimate maths every reader shares (T-2764, T-2908): the contract rule, the session
times of a read, the implied open and its score, and the score of every fixed read from history bars.

Owned with market_data.gift_nifty (the store and the Kite reads stay there); the backtest's gap study reads the same
functions, so the live estimate, the daily score and the study never carry two copies of a formula. RESEARCH until
proven; never a gate, never an order. Session times come only from shared.session; IST throughout.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from pathlib import Path

import shared.session
from shared.contracts.session_date import IST   # the one IST zone

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "gift_nifty.yaml"
SCORED, UNSCORED = "SCORED", "UNSCORED"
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
    for block in ("instrument", "basis", "estimate", "live", "history", "hours"):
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


def gap_side(gap_pct: float, cfg: dict) -> str:
    """UP / DOWN / FLAT of a gap (estimate.flat_gap_pct, the same split the study and the calibration use)."""
    flat = float(cfg["estimate"]["flat_gap_pct"])
    return "UP" if gap_pct >= flat else "DOWN" if gap_pct <= -flat else "FLAT"
