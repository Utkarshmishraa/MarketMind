"""T-3525 (owner 14 Nov 2026, multi-leg strategy platform, Phase 0): one strategy parent with child legs.

Any trade is a strategy: one leg (a single option buy, a stock, a future) or several (a long CE + short CE spread, a
future with its protective put). This contract is the one vocabulary and the one combination rule every service uses;
the store is the trades service's (docs/ARCHITECTURE.md "Strategies: one parent, its legs"). Pure: no I/O, no clock.
Decision support only: nothing here places, modifies or cancels an order.

Rules:
  * a leg says what it is, never what it is guessed to be: transaction side BUY / SELL (a negative quantity is a SELL;
    a side that contradicts the quantity's sign is refused), instrument EQUITY / FUTURE / OPTION, and an option's right
    CE / PE with its strike. A short put is SELL + PE: never read as a long put;
  * a leg belongs to at most one strategy (``conflicts``);
  * the strategy's P&L is its legs' P&L added once each (``combine``): a leg counted twice is refused, and one unknown
    leg figure makes that strategy figure unknown (None with the legs named), never 0. The strategy figure is a view of
    its legs, never added to a day total beside them;
  * a grouping the system finds (same underlying, legs opened close together, a protective hedge) is SUGGESTED; it is a
    strategy of record only after the owner confirms it.
Payoff, Greeks and margin maths are not here (the strategy maths engine); marks, Greeks, margin snapshots and research
runs are later phases, named in ``LATER_PHASES`` and served as unknown until they exist.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from math import gcd
from typing import Any, Iterable

from shared.contracts.numeric import finite_number as _num

CONTRACT = "strategy.v1"
SOURCES = ("IDEA", "PERSONAL", "PAPER")            # where the strategy came from
REF_KINDS = ("PERSONAL_LEG", "IDEA", "PAPER")      # what a leg references (a personal_positions row, an idea, a paper row)
SIDES = ("BUY", "SELL")
EFFECTS = ("OPEN", "CLOSE")                        # the leg opens exposure, or closes an existing leg (an adjustment)
INSTRUMENTS = ("EQUITY", "FUTURE", "OPTION")
RIGHTS = ("CE", "PE")
ROLES = ("SINGLE", "BASE", "PROTECTION", "LONG_WING", "SHORT_WING", "UNDERLYING", "OTHER")
EVENTS = ("PROPOSED", "QUALIFIED", "PAPER", "ENTERED", "ADJUSTED", "CLOSED", "EXPIRED", "SETTLED")
DIRECTIONS = ("BULLISH", "BEARISH", "NEUTRAL")
# how a grouping exists: the owner confirmed it (stored), the system suggests it (never stored), or one leg alone
CONFIRMED, SUGGESTED, IMPLICIT = "CONFIRMED", "SUGGESTED", "IMPLICIT"
PROTECTIVE_HEDGE = "PROTECTIVE_HEDGE"              # the family of a protective put / call pair (trades.hedges)
SINGLE_LEG = "SINGLE_LEG"
PNL_BASIS = "the legs' own P&L added, each leg once (realised + open), gross of charges"
LATER_PHASES = {
    "marks": "per-leg marks over time: a later phase",
    "greeks": "the strategy's Greeks: a later phase (the strategy maths engine)",
    "margin": "a margin snapshot of the whole strategy: a later phase (Kite basket margin)",
    "research": "research runs of this structure: a later phase",
}


def _up(value: Any) -> str:
    return str(value or "").strip().upper()


def leg_key(ref_kind: str, leg_ref: str) -> str:
    """The one identity of a leg across strategies: what it references (``PERSONAL_LEG:<position id>``)."""
    if ref_kind not in REF_KINDS or not str(leg_ref or "").strip():
        raise ValueError(f"a leg references one of {', '.join(REF_KINDS)} by a non-empty id")
    return f"{ref_kind}:{leg_ref}"


def instrument_of(raw: dict) -> str:
    kind = _up(raw.get("instrument_type") or raw.get("kind"))
    kind = {"STOCK": "EQUITY", "EQ": "EQUITY", "FUT": "FUTURE", "OPT": "OPTION"}.get(kind, kind)
    if kind not in INSTRUMENTS:
        raise ValueError(f"instrument type {kind or 'missing'}: one of {', '.join(INSTRUMENTS)}")
    return kind


def side_of(raw: dict) -> str:
    """BUY or SELL from the stated side and the quantity's sign; a contradiction is refused, never guessed."""
    stated = _up(raw.get("transaction_side") or raw.get("side") or raw.get("transaction_type"))
    stated = {"LONG": "BUY", "SHORT": "SELL"}.get(stated, stated)
    qty = _num(raw.get("quantity"))
    signed = None if not qty else ("SELL" if qty < 0 else "BUY")
    if stated and stated not in SIDES:
        raise ValueError(f"transaction side {stated}: BUY or SELL")
    if stated and signed and stated != signed:
        raise ValueError(f"side {stated} contradicts the quantity {qty:g}")
    side = stated or signed
    if side is None:
        raise ValueError("no side and no signed quantity: the leg's side is unknown")
    return side


def right_of(raw: dict) -> str | None:
    right = _up(raw.get("option_right") or raw.get("option_type") or raw.get("right"))
    if not right:
        symbol = _up(raw.get("tradingsymbol"))
        right = symbol[-2:] if symbol[-2:] in RIGHTS else ""
    return right or None


def leg(raw: dict, *, ref_kind: str, leg_ref: str, role: str = "SINGLE", side: str | None = None,
        position_effect: str = "OPEN") -> dict:
    """One normalised leg of a strategy (refusing what it cannot state). ``side`` overrides the read side (a caller
    that has already decided it); the quantity is kept unsigned, the side carries the sign."""
    role, effect = _up(role), _up(position_effect)
    if role not in ROLES:
        raise ValueError(f"role {role}: one of {', '.join(ROLES)}")
    if effect not in EFFECTS:
        raise ValueError(f"position effect {effect}: OPEN or CLOSE")
    kind = instrument_of(raw)
    side = side or side_of(raw)
    if side not in SIDES:
        raise ValueError(f"transaction side {side}: BUY or SELL")
    right, strike = right_of(raw), _num(raw.get("strike"))
    if kind == "OPTION" and (right not in RIGHTS or strike is None):
        raise ValueError("an option leg needs its right (CE / PE) and strike")
    if kind != "OPTION":
        right, strike = None, None
    qty = _num(raw.get("quantity"))
    lot = _num(raw.get("lot_size"))
    expiry = raw.get("expiry")
    return {"leg_key": leg_key(ref_kind, str(leg_ref)), "ref_kind": ref_kind, "leg_ref": str(leg_ref),
            "transaction_side": side, "position_effect": effect, "instrument_type": kind, "option_right": right,
            "role": role, "quantity": abs(qty) if qty is not None else None, "lot_size": lot,
            "expiry": None if expiry in (None, "") else str(expiry)[:10], "strike": strike,
            "exchange": raw.get("exchange") or None, "tradingsymbol": raw.get("tradingsymbol") or None,
            "instrument_token": None if raw.get("instrument_token") in (None, "") else str(raw["instrument_token"]),
            "underlying": _up(raw.get("underlying")) or None}


def exposure(leg_: dict) -> str:
    """What the leg holds in words of exposure: LONG_CALL, SHORT_PUT, LONG_FUTURE, SHORT_EQUITY ..."""
    long_ = "LONG" if leg_["transaction_side"] == "BUY" else "SHORT"
    if leg_["instrument_type"] == "OPTION":
        return f"{long_}_{'CALL' if leg_['option_right'] == 'CE' else 'PUT'}"
    return f"{long_}_{leg_['instrument_type']}"


def leg_direction(leg_: dict) -> str:
    """One leg's view: a long call, a short put, a long future or stock gains when the underlying rises."""
    up = {"LONG_CALL", "SHORT_PUT", "LONG_FUTURE", "LONG_EQUITY"}
    return "BULLISH" if exposure(leg_) in up else "BEARISH"


def quantity_ratios(legs: list[dict]) -> list[int | None]:
    """Each leg's lots over the legs' common divisor (1:1 spread, 1:2 ratio); None for all when a lot is unknown."""
    lots = []
    for item in legs:
        q, lot = item.get("quantity"), item.get("lot_size")
        if q is None or not lot or q % lot:
            return [None] * len(legs)
        lots.append(int(q // lot))
    common = 0
    for n in lots:
        common = gcd(common, n)
    return [n // common if common else None for n in lots]


def strategy(*, strategy_id: str, source: str, legs: list[dict], origin: str = CONFIRMED, family: str | None = None,
             thesis: str | None = None, direction: str | None = None, horizon: str | None = None,
             underlying: str | None = None, status: str | None = None, account_id: str | None = None,
             source_ref: str | None = None) -> dict:
    """One strategy parent with its legs (legs already normalised by ``leg``). A strategy holds legs of one
    underlying; a one-leg strategy's direction is its leg's, a several-leg one's only what is stated."""
    if source not in SOURCES:
        raise ValueError(f"source {source}: one of {', '.join(SOURCES)}")
    if not legs:
        raise ValueError("a strategy has at least one leg")
    if (twice := conflicts([item["leg_key"] for item in legs], {})):
        raise ValueError(f"a leg is listed twice: {', '.join(twice)}")
    roots = {item.get("underlying") for item in legs} - {None}
    if underlying is None and len(roots) == 1:
        underlying = next(iter(roots))
    if len(roots) > 1 or (underlying and roots and roots != {_up(underlying)}):
        raise ValueError("a strategy's legs are on one underlying")
    if direction is not None and _up(direction) not in DIRECTIONS:
        raise ValueError(f"direction {direction}: one of {', '.join(DIRECTIONS)}")
    if status is not None and _up(status) not in EVENTS:
        raise ValueError(f"status {status}: one of {', '.join(EVENTS)}")
    ratios = quantity_ratios(legs)
    out_legs = [{**item, "quantity_ratio": r} for item, r in zip(legs, ratios)]
    if direction is None and len(legs) == 1:
        direction = leg_direction(legs[0])
    return {"contract": CONTRACT, "strategy_id": strategy_id, "source": source, "source_ref": source_ref,
            "origin": origin, "family": family or (SINGLE_LEG if len(legs) == 1 else None), "thesis": thesis,
            "underlying": _up(underlying) or None, "direction": _up(direction) or None, "horizon": horizon,
            "status": _up(status) or None, "account_id": account_id, "legs": out_legs,
            "structure": " + ".join(exposure(item) for item in legs)}


def one_leg(raw: dict, *, source: str, ref_kind: str, leg_ref: str, **fields) -> dict:
    """A single-leg trade (an idea, a personal leg) as its one-leg strategy, derived on read (never stored)."""
    item = leg(raw, ref_kind=ref_kind, leg_ref=leg_ref)
    return strategy(strategy_id=f"one:{item['leg_key']}", source=source, legs=[item], origin=IMPLICIT, **fields)


def conflicts(keys: Iterable[str], owned: dict[str, str], strategy_id: str | None = None) -> list[str]:
    """The legs that cannot join ``strategy_id``: listed twice, or already in another strategy (``owned``: leg key ->
    strategy id). A leg belongs to at most one strategy."""
    seen, bad = set(), []
    for key in keys:
        if key in seen or (owned.get(key) not in (None, strategy_id)):
            bad.append(key)
        seen.add(key)
    return bad


def combine(figures: list[dict]) -> dict:
    """The strategy's P&L from its legs' figures [{leg_key, realised, unrealised}], each leg once. Any unknown part
    makes that sum unknown (None, the legs named), never 0. A leg listed twice is refused (no double count)."""
    if (twice := conflicts([f["leg_key"] for f in figures], {})):
        raise ValueError(f"a leg's P&L is listed twice: {', '.join(twice)}")
    realised = [_num(f.get("realised")) for f in figures]
    unrealised = [_num(f.get("unrealised")) for f in figures]
    unknown = [f["leg_key"] for f, r, u in zip(figures, realised, unrealised) if r is None or u is None]
    r_sum = None if None in realised else round(sum(realised), 2)
    u_sum = None if None in unrealised else round(sum(unrealised), 2)
    total = None if r_sum is None or u_sum is None else round(r_sum + u_sum, 2)
    return {"realised": r_sum, "unrealised": u_sum, "total": total, "legs_counted": len(figures),
            "unknown_legs": unknown, "basis": PNL_BASIS,
            "reason": None if total is not None else f"no P&L for {', '.join(unknown)}, so no combined figure"}


def _at(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def suggest(legs: list[dict], window_minutes: float, taken: Iterable[str] = ()) -> list[dict]:
    """Groupings to SUGGEST (the owner confirms): open legs of one account and one underlying opened within
    ``window_minutes`` of the group's first leg, two legs or more, none already in a strategy. ``legs``:
    [{leg_key, underlying, account_id, opened_at}]; a leg with no underlying or time is never grouped."""
    taken = set(taken)
    by_root: dict[tuple, list[tuple[datetime, dict]]] = {}
    for item in legs:
        at = _at(item.get("opened_at"))
        if item["leg_key"] in taken or not item.get("underlying") or at is None:
            continue
        by_root.setdefault((item.get("account_id"), _up(item["underlying"])), []).append((at, item))
    found = []
    for (account, root), rows in sorted(by_root.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        rows.sort(key=lambda r: (r[0], r[1]["leg_key"]))
        group: list[tuple[datetime, dict]] = []
        for at, item in rows + [(None, None)]:
            if item is not None and group and (at - group[0][0]).total_seconds() <= window_minutes * 60:
                group.append((at, item))
                continue
            if len(group) >= 2:
                keys = [g[1]["leg_key"] for g in group]
                found.append({"suggestion_id": "suggest:" + hashlib.sha256("|".join(keys).encode()).hexdigest()[:16],
                              "origin": SUGGESTED, "underlying": root, "account_id": account, "leg_keys": keys,
                              "why": f"{len(keys)} legs on {root} opened within {window_minutes:g} minutes"})
            group = [(at, item)] if item is not None else []
    return found
