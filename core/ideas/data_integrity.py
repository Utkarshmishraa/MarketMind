"""T-409 / U2 (user 8 Oct 2026, 'use kite'): single-source data-integrity checks for the NIFTY market-context card.

Kite is the only live source (Insight is computed from Kite, so it is not independent). Instead of "two independent
sources must agree" (which could never pass and was labelled "providers disagree"), the card's evidence is checked for
being fresh and internally consistent (docs/designs/T-409-nifty-engine-design.md section 4):

| Check              | Rule                                                                  | Mode                          |
|--------------------|-----------------------------------------------------------------------|-------------------------------|
| SPOT_FRESH         | Kite NIFTY observation age <= freshness_seconds (INDEX continuous)    | blocking (fails closed)       |
| OPTION_QUOTE_FRESH | Kite-built option chain timestamp age <= freshness_seconds (F&O)      | blocking                      |
| OPTION_DEPTH_SANE  | ATM CE and PE: bid > 0, ask > bid, ask - bid >= one tick (0.05) [K2]  | blocking                      |
| CANDLE_CONTINUITY  | today's closed 5-minute bars have no missing bucket up to the latest  | blocking                      |
| FUT_SPOT_BASIS     | |F - S e^{rT}| / S (dividends ignored)                                | report-only (band UNCALIBRATED)|
| PARITY_FORWARD     | K + (C - P) e^{rT} from ATM mids vs F (or S e^{rT}) [Stoll 1969]      | report-only (band UNCALIBRATED)|

Spot-based checks are UNAVAILABLE in the INDEX frozen window (15:15-15:35 by config/session_schedule.yaml, NSE/CMTR/
73362 section 6.5), and every session check is UNAVAILABLE outside a trading session. The report-only bands are set
from >= 20 sessions of recorded residuals before they may block (design section 4, Quant). These checks cannot detect
a price that is wrong for the whole Kite feed: the card always says "single live source: Kite".
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any, Iterable

import shared.session

PASS, FAIL, UNAVAILABLE, REPORT_ONLY = "PASS", "FAIL", "UNAVAILABLE", "REPORT_ONLY"
BLOCKING_CHECKS = ("SPOT_FRESH", "OPTION_QUOTE_FRESH", "OPTION_DEPTH_SANE", "CANDLE_CONTINUITY")
REPORT_ONLY_CHECKS = ("FUT_SPOT_BASIS", "PARITY_FORWARD")
OPTION_TICK = 0.05   # NSE index option tick size (Kite quote depth [K2]); a sane two-sided book is at least one tick wide
SINGLE_SOURCE_LINE = "Single live source: Kite (Insight is computed from Kite and is not an independent source)"
from ideas.clock import IST


def _real(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else None


def _check(name: str, status: str, detail: str, **values) -> dict:
    return {"name": name, "status": status, "detail": detail,
            "mode": "report" if name in REPORT_ONLY_CHECKS else "blocking", **values}


def _age_check(name: str, observed: Any, now: datetime, limit: float, what: str) -> dict:
    stamp = _parse(observed)
    if stamp is None:
        return _check(name, FAIL, f"{what}: no observation timestamp (missing data fails closed)")
    age = (now - stamp).total_seconds()
    if not -5 <= age <= limit:
        return _check(name, FAIL, f"{what} is {age:.0f} s old (limit {limit:g} s)", age_seconds=round(age, 1))
    return _check(name, PASS, f"{what} is {max(age, 0):.0f} s old (limit {limit:g} s)", age_seconds=round(age, 1))


def _atm_row(chain: Any, atm_strike: Any) -> dict | None:
    rows = (chain.get("strikes") or chain.get("chain")) if isinstance(chain, dict) else None
    if not isinstance(rows, list) or not _real(atm_strike):
        return None
    found = [r for r in rows if isinstance(r, dict) and _real(r.get("strikePrice"))
             and abs(r["strikePrice"] - atm_strike) < 1e-9]
    return found[0] if len(found) == 1 else None


def _book(leg: Any) -> tuple[float | None, float | None]:
    if not isinstance(leg, dict):
        return None, None
    bid = next((leg[k] for k in ("bidprice", "bidPrice", "bid") if leg.get(k) is not None), None)
    ask = next((leg[k] for k in ("askPrice", "askprice", "ask") if leg.get(k) is not None), None)
    return (float(bid) if _real(bid) else None), (float(ask) if _real(ask) else None)


def depth_check(row: dict | None) -> dict:
    if row is None:
        return _check("OPTION_DEPTH_SANE", FAIL, "ATM strike row missing from the option chain")
    problems, books = [], {}
    for side in ("CE", "PE"):
        bid, ask = _book(row.get(side))
        books[side] = {"bid": bid, "ask": ask}
        if bid is None or ask is None or bid <= 0 or ask <= 0:
            problems.append(f"{side} book empty or one-sided")
        elif ask <= bid:
            problems.append(f"{side} book crossed or locked (bid {bid:g} >= ask {ask:g})")
        elif ask - bid < OPTION_TICK - 1e-9:
            problems.append(f"{side} spread {ask - bid:.4f} is below one tick ({OPTION_TICK})")
    if problems:
        return _check("OPTION_DEPTH_SANE", FAIL, "; ".join(problems), books=books)
    return _check("OPTION_DEPTH_SANE", PASS, "ATM CE and PE books two-sided, ask above bid by at least one tick",
                  books=books)


def candle_continuity(candles: Iterable[Any], session_open: datetime, now: datetime, minutes: int = 5) -> dict:
    """Today's closed bars from the session open: consecutive buckets with no gap, and (in session) the latest bucket
    that has closed by ``now`` is present. Bars are objects with ``open_time`` / ``close_time`` (UTC datetimes)."""
    step = timedelta(minutes=minutes)
    bars = sorted((c for c in candles if c.open_time >= session_open), key=lambda c: c.open_time)
    if not bars:
        return _check("CANDLE_CONTINUITY", FAIL, "no closed 5-minute bar for today's session")
    if bars[0].open_time != session_open:
        return _check("CANDLE_CONTINUITY", FAIL, f"first bar opens at {bars[0].open_time.isoformat()}, "
                                                 f"not at the session open {session_open.isoformat()}")
    for left, right in zip(bars, bars[1:]):
        if right.open_time - left.open_time != step:
            return _check("CANDLE_CONTINUITY", FAIL, f"missing bucket(s) after {left.open_time.isoformat()}")
    if bars[-1].close_time > now:
        return _check("CANDLE_CONTINUITY", FAIL, "the last bar has not closed yet (forming bar)")
    expected_last_open = session_open + step * (int((now - session_open) / step) - 1)
    if bars[-1].open_time < expected_last_open:
        return _check("CANDLE_CONTINUITY", FAIL, f"latest closed bucket {expected_last_open.isoformat()} missing "
                                                 f"(last bar {bars[-1].open_time.isoformat()})")
    return _check("CANDLE_CONTINUITY", PASS, f"{len(bars)} consecutive closed 5-minute bars from the open",
                  bars=len(bars))


def parity_forward(strike: float, call_mid: float, put_mid: float, rate: float, years: float) -> float:
    """Forward implied by put-call parity for European options: C - P = (F - K) e^{-rT}  =>  F = K + (C - P) e^{rT}."""
    return strike + (call_mid - put_mid) * math.exp(rate * years)


def run_checks(*, now: datetime, spot_price: Any, spot_observed_at: Any, chain: Any, atm_strike: Any,
               session_candles: Iterable[Any], session_open: datetime, freshness_seconds: float, rate: float,
               future_price: Any = None, schedule: shared.session.Schedule | None = None) -> dict:
    """Every check PASS / FAIL / UNAVAILABLE (report-only checks: REPORT_ONLY with the measured residual).

    ``status``: FAIL if a blocking check failed, UNVERIFIED if a blocking check is unavailable (outside the session or
    the index frozen window), PASS only when every blocking check passed. ``evidence_usable`` is True only for PASS:
    the card's evidence fails closed."""
    sched = schedule or shared.session.load()
    ist = now.astimezone(IST)
    day: date = ist.date()
    trading = sched.is_trading_day(day) is True
    frozen = sched.window(day, "INDEX", "frozen") if trading else None
    t = ist.time().replace(tzinfo=None)
    in_frozen = bool(frozen and frozen[0] <= t < frozen[1])
    index_open = trading and sched.in_continuous(now, "INDEX")
    fo_open = trading and sched.in_continuous(now, "FO")
    phase = ("INDEX_FROZEN" if in_frozen else "CONTINUOUS" if index_open else
             "FO_ONLY" if fo_open else "CLOSED")
    checks: list[dict] = []

    # T-1116: plain words with today's hours from the one session schedule (no hard-coded times, no "continuous session")
    def hours(segment: str, phase: str = "continuous") -> str:
        w = sched.window(day, segment, phase) if trading else None
        return f"{w[0].strftime('%H:%M')}-{w[1].strftime('%H:%M')}" if w else ""

    def closed_words(what: str, segment: str) -> str:
        if not trading:
            return f"{what} not trading: {day.isoformat()} is not a verified trading day"
        span = hours(segment)
        return f"{what} not trading now (today {span} IST, session schedule)" if span else f"{what} not trading now"

    # SPOT_FRESH
    if not index_open:
        why = (f"index price frozen {hours('INDEX', 'frozen')} IST for the closing auction (session schedule)"
               if in_frozen else closed_words("index", "INDEX"))
        checks.append(_check("SPOT_FRESH", UNAVAILABLE, why))
    else:
        checks.append(_age_check("SPOT_FRESH", spot_observed_at, now, freshness_seconds, "Kite NIFTY observation"))

    # OPTION_QUOTE_FRESH / OPTION_DEPTH_SANE (options trade to the F&O close, 15:40)
    row = _atm_row(chain, atm_strike)
    if not fo_open:
        checks.append(_check("OPTION_QUOTE_FRESH", UNAVAILABLE, closed_words("F&O", "FO")))
        checks.append(_check("OPTION_DEPTH_SANE", UNAVAILABLE, closed_words("F&O", "FO")))
    else:
        observed = (chain.get("timestamp") or chain.get("observed_at")) if isinstance(chain, dict) else None
        checks.append(_age_check("OPTION_QUOTE_FRESH", observed, now, freshness_seconds, "Kite-built option chain"))
        checks.append(depth_check(row))

    # CANDLE_CONTINUITY
    if not trading or t < session_open.astimezone(IST).time().replace(tzinfo=None):
        checks.append(_check("CANDLE_CONTINUITY", UNAVAILABLE, "no trading session yet today"))
    else:
        checks.append(candle_continuity(session_candles, session_open, now))

    # Report-only: FUT_SPOT_BASIS and PARITY_FORWARD
    expiry, years = None, None
    try:
        expiry = date.fromisoformat(str((row or {}).get("expiryDate") or (chain or {}).get("expiry")))
        # T-3597: these checks read the NIFTY chain only (nifty_context_source): an index option's expiry instant
        years = (shared.session.option_expiry_at(expiry, sched, index=True) - now).total_seconds() / (365 * 86400)
    except (TypeError, ValueError, AttributeError, shared.session.ScheduleError):
        years = None
    spot_ok = index_open and _real(spot_price) and spot_price > 0
    if not _real(future_price):
        checks.append(_check("FUT_SPOT_BASIS", UNAVAILABLE,
                             "near-month NIFTY future quote not fetched yet (design B2, shared Kite limiter)"))
    elif not spot_ok or years is None or years <= 0:
        checks.append(_check("FUT_SPOT_BASIS", UNAVAILABLE, "spot frozen/closed or expiry instant unknown"))
    else:
        basis = abs(future_price - spot_price * math.exp(rate * years)) / spot_price * 100
        checks.append(_check("FUT_SPOT_BASIS", REPORT_ONLY, "band UNCALIBRATED: recorded, never blocks yet",
                             residual_pct=round(basis, 4)))
    c_bid, c_ask = _book((row or {}).get("CE"))
    p_bid, p_ask = _book((row or {}).get("PE"))
    mids_ok = all(_real(v) and v > 0 for v in (c_bid, c_ask, p_bid, p_ask)) and c_ask > c_bid and p_ask > p_bid
    reference, basis_name = (future_price, "NEAR_MONTH_FUTURE") if _real(future_price) else (
        (spot_price * math.exp(rate * years), "SPOT_CARRY (dividends ignored)") if spot_ok and years else (None, None))
    if not mids_ok or years is None or years <= 0 or reference is None:
        checks.append(_check("PARITY_FORWARD", UNAVAILABLE,
                             "needs two-sided ATM CE/PE books, a known expiry instant and a live reference"))
    else:
        forward = parity_forward(float(atm_strike), (c_bid + c_ask) / 2, (p_bid + p_ask) / 2, rate, years)
        half_spreads = ((c_ask - c_bid) + (p_ask - p_bid)) / 2 * math.exp(rate * years)
        residual = forward - reference
        checks.append(_check("PARITY_FORWARD", REPORT_ONLY, "band UNCALIBRATED: recorded, never blocks yet",
                             forward=round(forward, 2), reference=round(reference, 2), reference_basis=basis_name,
                             residual_points=round(residual, 2), within_half_spreads=abs(residual) <= half_spreads))

    blocking = [c for c in checks if c["name"] in BLOCKING_CHECKS]
    if any(c["status"] == FAIL for c in blocking):
        status = "FAIL"
    elif any(c["status"] != PASS for c in blocking):
        status = "UNVERIFIED"
    else:
        status = "PASS"
    return {"status": status, "evidence_usable": status == "PASS", "phase": phase, "checks": checks,
            "failed": [c["name"] for c in blocking if c["status"] == FAIL],
            "unavailable": [c["name"] for c in blocking if c["status"] == UNAVAILABLE],
            "source_line": SINGLE_SOURCE_LINE, "rate": rate,
            "limits": "These checks find stale, frozen or inconsistent Kite data; they cannot detect a price that is "
                      "wrong for the whole Kite feed."}
