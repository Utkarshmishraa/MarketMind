"""Stage 0 of D-015 (owner 21 Nov 2026: approved, stage 0 only): the pre-trade checks every would-be order passes.

PURE: no clock of its own, no I/O except ``load_freeze_limits`` (one config read), no transport. The dry-run recorder
(trades/dry_run_book.py) runs them for every order it builds and stores the verdict beside the request; a failed check refuses
the order (fail CLOSED: a missing input is a failure, never a pass). Nothing here sends anything.

  session   an order is judged at its send time through shared.session (the one session owner): only inside a verified
            CONTINUOUS session of the order's segment; the pre-open, a break, the closing auction, a closed or unverified
            day are refused.
  band      price band / circuit: the order's prices (limit, trigger, GTT legs) must lie inside the day's band of the
            contract. The repo holds NO dated NSE or BSE band facts, so the band is an INPUT (``price_band`` on the paper row:
            lower, upper, as_of, source: the circuit limits of a Kite quote); without it, or with one dated another day, the
            order is refused "band not known". Every price must also be on the tick.
  freeze    the exchange's quantity freeze limit (config/instruments.yaml freeze_quantity: index limits in UNITS, NSE/FAOP/76693,
            from 5 Oct 2026): above it the exchange rejects the order. Stage 0 REFUSES (the stage-1 rule, docs/ARCHITECTURE.md
            section 14.2: autoslice false) and says how many orders of what size a split would take; no limit known for the
            underlying (stock F&O needs the MWPL; BSE not read): refused "freeze limit not known".
  market protection   Kite Connect v3 "Orders" (https://kite.trade/docs/connect/v3/orders/, read 21 Nov 2026): a MARKET or SL-M
            order needs ``market_protection`` = -1 (automatic) or above 0 up to 100; 0 is not accepted. It has no effect on
            LIMIT and SL, so those carry none.
  tag       alphanumeric, at most 20 characters (same page)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from shared.contracts.numeric import parse_number

PASS, FAIL = "PASS", "FAIL"
KITE_ORDERS_DOC = {"url": "https://kite.trade/docs/connect/v3/orders/", "title": "Kite Connect v3: Orders",
                   "retrieved": "2026-11-21"}
FREEZE_SOURCE = "NSE/FAOP/76693 (index limits from 5 Oct 2026); NSE/FAOP/73928 ch. 1.9 (larger orders are rejected)"
INSTRUMENTS_PATH = Path(__file__).resolve().parents[1] / "config" / "instruments.yaml"
TAG_MAX = 20
KITE_MAX_SLICES = 10            # Kite docs: one auto-slice order makes at most 10 slices
MARKET_TYPES = frozenset({"MARKET", "SL-M"})

SESSION_CLOSED, PRE_OPEN, SESSION_UNVERIFIED = "SESSION_CLOSED", "SESSION_PRE_OPEN", "SESSION_UNVERIFIED"
BAND_UNKNOWN, OUTSIDE_BAND, OFF_TICK = "BAND_NOT_KNOWN", "OUTSIDE_PRICE_BAND", "OFF_TICK"
FREEZE_QTY, FREEZE_UNKNOWN = "OVER_FREEZE_QUANTITY", "FREEZE_LIMIT_NOT_KNOWN"
MARKET_PROTECTION, BAD_TAG = "MARKET_PROTECTION_INVALID", "TAG_INVALID"
TEXT = {
    SESSION_CLOSED: "the market is not in a continuous session at the send time",
    PRE_OPEN: "the send time is in the pre-open: no order is sent then",
    SESSION_UNVERIFIED: "the trading day is not verified, so the session is unknown (fail closed)",
    BAND_UNKNOWN: "the day's price band of this contract is not known (the repo holds no dated band facts): refused",
    OUTSIDE_BAND: "a price of the order is outside the contract's price band",
    OFF_TICK: "a price of the order is not on the tick",
    FREEZE_QTY: "the quantity is above the exchange's freeze limit: the exchange would reject it (stage 0 refuses, no split)",
    FREEZE_UNKNOWN: "the exchange freeze limit of this underlying is not known: refused",
    MARKET_PROTECTION: "a market order needs market protection of -1 or above 0 up to 100 (0 is rejected by Kite)",
    BAD_TAG: "the tag is not alphanumeric within 20 characters",
}


def _check(name: str, ok: bool, code: str | None, detail: str, **extra: Any) -> dict:
    return {"check": name, "result": PASS if ok else FAIL, "code": None if ok else code, "detail": detail, **extra}


# -- session --------------------------------------------------------------------------------------------------------------
def session_check(at: datetime | None, exchange: str | None, schedule=None) -> dict:
    """Is ``exchange`` in a verified continuous session at ``at``? (shared.session: the one owner of session state)."""
    from shared import session as clock
    if at is None or at.tzinfo is None or exchange not in ("NFO", "BFO", "NSE", "BSE"):
        return _check("session", False, SESSION_UNVERIFIED, "no send time or no known exchange")
    sched = schedule or clock.load()
    if exchange == "BFO":
        live = clock.bse_fo_in_session(at, sched)
        if live is None:
            return _check("session", False, SESSION_UNVERIFIED, "no BSE derivatives session is known for that day")
        phase = "continuous" if live else "closed"
    else:
        phase = sched.segment_phase(at, "FO" if exchange == "NFO" else "CM_CAS")
    if phase == "continuous":
        return _check("session", True, None, "continuous session", phase=phase)
    code = {"pre_open": PRE_OPEN, "unknown": SESSION_UNVERIFIED}.get(phase, SESSION_CLOSED)
    return _check("session", False, code, f"{exchange} is {phase.replace('_', ' ')} at the send time", phase=phase)


# -- prices ---------------------------------------------------------------------------------------------------------------
def request_prices(request: dict) -> list[float]:
    """Every price the request puts on the exchange: limit, trigger, and the legs of a GTT (positive values only)."""
    values: list[Any] = [request.get("price"), request.get("trigger_price")]
    if isinstance(request.get("orders"), list):
        values += [o.get("price") for o in request["orders"] if isinstance(o, dict)]
        values += list((request.get("condition") or {}).get("trigger_values") or [])
    return [p for p in (parse_number(v) for v in values) if p is not None and p > 0]


def _on_tick(price: float, tick: float) -> bool:
    steps = price / tick
    return abs(steps - round(steps)) < 1e-6


def band_check(request: dict, band: Any, send_at: datetime | None, tick: float) -> list[dict]:
    """The price band and tick checks of one request. ``band`` {lower, upper, as_of (YYYY-MM-DD), source} or None."""
    from shared import session as clock
    prices = request_prices(request)
    out = [_check("tick", all(_on_tick(p, tick) for p in prices), OFF_TICK,
                  f"prices {prices} on the {tick:g} tick", prices=prices)]
    lower = parse_number(band.get("lower")) if isinstance(band, dict) else None
    upper = parse_number(band.get("upper")) if isinstance(band, dict) else None
    day = send_at.astimezone(clock.IST).date().isoformat() if send_at and send_at.tzinfo else None
    if lower is None or upper is None or not 0 < lower < upper or not day or str(band.get("as_of")) != day:
        why = "none given" if not isinstance(band, dict) else f"given {band.get('as_of')!s} for send day {day}"
        out.append(_check("price_band", False, BAND_UNKNOWN, f"price band NOT KNOWN ({why})"))
        return out
    bad = [p for p in prices if not lower <= p <= upper]
    out.append(_check("price_band", not bad, OUTSIDE_BAND,
                      f"band {lower:g}..{upper:g} ({band.get('source') or 'source not named'}), outside: {bad}" if bad
                      else f"prices inside the band {lower:g}..{upper:g} ({band.get('source') or 'source not named'})",
                      band={"lower": lower, "upper": upper, "as_of": str(band.get("as_of"))}))
    return out


# -- freeze quantity ------------------------------------------------------------------------------------------------------
def load_freeze_limits(path: Path | str | None = None) -> dict:
    """config/instruments.yaml freeze_quantity.index_units ({UNDERLYING: units}); {} when unreadable (then every limit is
    unknown and the order is refused)."""
    from config_cache import load_yaml_view
    try:
        block = (load_yaml_view(path or INSTRUMENTS_PATH) or {}).get("freeze_quantity")
    except (OSError, ValueError):
        return {}
    units = (block or {}).get("index_units") if isinstance(block, dict) else None
    return {str(k).upper(): int(v) for k, v in (units or {}).items()
            if isinstance(v, int) and not isinstance(v, bool) and v > 0}


def freeze_slices(quantity: int, lot_size: int, limit: int) -> list[int]:
    """How a split would run: whole-lot slices of at most ``limit`` units. [] when one lot alone is above the limit."""
    per = (limit // lot_size) * lot_size if lot_size > 0 else 0
    if per <= 0 or quantity <= 0:
        return []
    full, rest = divmod(quantity, per)
    return [per] * full + ([rest] if rest else [])


def freeze_check(underlying: str | None, quantity: Any, lot_size: Any, limits: dict) -> dict:
    name = str(underlying or "").upper()
    limit, qty, lot = limits.get(name), parse_number(quantity), parse_number(lot_size)
    if limit is None:
        return _check("freeze_quantity", False, FREEZE_UNKNOWN,
                      f"no freeze limit known for {name or 'this underlying'} (config/instruments.yaml holds the index limits only)",
                      source=FREEZE_SOURCE)
    if qty is None or qty <= 0 or lot is None or lot <= 0:
        return _check("freeze_quantity", False, FREEZE_UNKNOWN, "quantity or lot size missing", source=FREEZE_SOURCE)
    if qty <= limit:
        return _check("freeze_quantity", True, None, f"{int(qty)} units, limit {limit}", limit=limit, source=FREEZE_SOURCE)
    slices = freeze_slices(int(qty), int(lot), limit)
    how = (f"a split would take {len(slices)} orders of at most {slices[0]} units" if slices and len(slices) <= KITE_MAX_SLICES
           else "no whole-lot split fits")
    return _check("freeze_quantity", False, FREEZE_QTY, f"{int(qty)} units above the limit {limit}; {how}", limit=limit,
                  slices=slices, source=FREEZE_SOURCE)


# -- market protection and tag --------------------------------------------------------------------------------------------
def market_protection_error(order_type: Any, value: Any) -> str | None:
    """The reason a request's market_protection is wrong, or None. MARKET / SL-M: -1 or above 0 up to 100 (0 rejected);
    LIMIT / SL: none (Kite: no effect there)."""
    kind = str(order_type or "").upper()
    number = parse_number(value) if not isinstance(value, bool) else None
    if kind in MARKET_TYPES:
        if number is None:
            return f"{kind} needs market_protection (-1 or above 0 up to 100)"
        if number != -1 and not 0 < number <= 100:
            return f"market_protection {number:g} is not accepted (0 is rejected; use -1 or above 0 up to 100)"
        return None
    if value is not None:
        return f"{kind or 'this order type'} carries no market_protection (it has no effect there)"
    return None


def tag_error(tag: Any) -> str | None:
    if not isinstance(tag, str) or not tag or not tag.isalnum() or not tag.isascii() or len(tag) > TAG_MAX:
        return "Kite's tag is alphanumeric, at most 20 characters"
    return None


def request_checks(request: dict) -> list[dict]:
    """Market protection and tag of a plain order request (a GTT has neither)."""
    if "order_type" not in request:
        return []
    mp = market_protection_error(request.get("order_type"), request.get("market_protection"))
    tag = tag_error(request.get("tag"))
    return [_check("market_protection", mp is None, MARKET_PROTECTION, mp or "valid"),
            _check("tag", tag is None, BAD_TAG, tag or f"{request.get('tag')} ({len(str(request.get('tag')))} characters)")]


# -- the whole pre-trade run ----------------------------------------------------------------------------------------------
def evaluate(intent: dict, send_at: datetime, *, tick: float, freeze: dict, schedule=None) -> list[dict]:
    """Session, tick, price band, freeze quantity, market protection and tag of one intent, every check run (the verdict
    lists them all; the first FAIL is the refusal). ``intent`` is dry_run_orders' intent dict (request, row, quantity)."""
    request = intent.get("request") or {}
    row = intent.get("row") or {}
    exchange = request.get("exchange") or (request.get("condition") or {}).get("exchange")
    checks = [session_check(send_at, exchange, schedule)]
    checks += band_check(request, row.get("price_band"), send_at, tick)
    checks.append(freeze_check(row.get("symbol"), intent.get("quantity"), row.get("lot_size"), freeze))
    checks += request_checks(request)
    return checks


def first_failure(checks: list[dict]) -> str | None:
    return next((c["code"] for c in checks if c["result"] == FAIL), None)
