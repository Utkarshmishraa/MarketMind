"""Long vs short from fills (T-3526, multi-leg platform Phase 1): which fills OPEN and which CLOSE a position.

Pure functions over the trades fill rows (``at``, ``side`` BUY | SELL, ``quantity``; the same rows
trades.fills_basis.build_legs reads) and the legs it builds (``side`` = the leg's opening side). INFORMATION ONLY.

The rule (segment-generic: options, futures and cash alike): from flat, a BUY opens a LONG and a SELL opens a SHORT
(an option writer); a fill against the open position closes it; a fill larger than the open position closes it and
opens the other side with the remainder (a flip). A carried opening quantity (signed: + long, - short) seeds the walk.
The side is NEVER inferred from CE / PE: a bought put is a long option, a sold call is a short option.
Phase 0 wires this into strategy legs; this module reads no store.
"""
from __future__ import annotations

BUY_TO_OPEN, SELL_TO_OPEN, SELL_TO_CLOSE, BUY_TO_CLOSE = "BUY_TO_OPEN", "SELL_TO_OPEN", "SELL_TO_CLOSE", "BUY_TO_CLOSE"
LONG, SHORT, FLAT = "LONG", "SHORT", "FLAT"


def _side(fill: dict) -> str | None:
    side = str((fill or {}).get("side") or (fill or {}).get("transaction_type") or "").strip().upper()
    return side if side in ("BUY", "SELL") else None


def _qty(fill: dict) -> int | None:
    raw = (fill or {}).get("quantity")
    if isinstance(raw, bool):
        return None
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    return int(number) if number > 0 and number == int(number) else None


def classify_fills(fills: list[dict], opening_quantity: int = 0) -> dict:
    """Walk one contract's fills oldest first. Returns {actions, position, net_quantity, opened_as, unknown}:
    ``actions`` one row per fill part ({at, side, quantity, action, position_after}), ``position`` LONG | SHORT | FLAT
    after the last fill, ``opened_as`` the side each position was opened as (in order), ``unknown`` the fills that
    could not be read (no BUY / SELL, no whole positive quantity): with any of them the result is not trusted
    (``position`` None)."""
    net = int(opening_quantity or 0)
    actions: list[dict] = []
    opened_as: list[str] = [LONG if net > 0 else SHORT] if net else []
    unknown: list[dict] = []
    for fill in sorted(fills or [], key=lambda f: (str(f.get("at") or ""), str(f.get("trade_id") or ""))):
        side, qty = _side(fill), _qty(fill)
        if side is None or qty is None:
            unknown.append(fill)
            continue
        sign = 1 if side == "BUY" else -1
        closing = min(qty, abs(net)) if net and (net > 0) != (sign > 0) else 0
        if closing:
            net += sign * closing
            actions.append(_row(fill, side, closing, SELL_TO_CLOSE if side == "SELL" else BUY_TO_CLOSE, net))
        rest = qty - closing
        if rest:
            if net == 0:
                opened_as.append(LONG if sign > 0 else SHORT)
            net += sign * rest
            actions.append(_row(fill, side, rest, BUY_TO_OPEN if side == "BUY" else SELL_TO_OPEN, net))
    return {"actions": actions, "net_quantity": None if unknown else net,
            "position": None if unknown else position_of(net), "opened_as": opened_as, "unknown": unknown}


def _row(fill: dict, side: str, qty: int, action: str, net_after: int) -> dict:
    return {"at": fill.get("at"), "side": side, "quantity": qty, "action": action,
            "trade_id": fill.get("trade_id"), "position_after": position_of(net_after)}


def position_of(net_quantity: int) -> str:
    return LONG if net_quantity > 0 else SHORT if net_quantity < 0 else FLAT


def leg_role(leg: dict, instrument: str | None = None) -> dict | None:
    """The role of one trades.fills_basis leg from its opening side: LONG (bought to open) or SHORT (sold to open:
    for an option, the writer). ``instrument`` OPTION | FUTURE | EQUITY only words the label; the side never does.
    None when the leg has no readable side."""
    side = str((leg or {}).get("side") or "").upper()
    if side not in ("BUY", "SELL"):
        return None
    role = LONG if side == "BUY" else SHORT
    kind = str(instrument or "").upper()
    label = {("OPTION", LONG): "option buyer (long)", ("OPTION", SHORT): "option writer (short)"}.get(
        (kind, role), role.lower())
    return {"role": role, "opened_by": BUY_TO_OPEN if role == LONG else SELL_TO_OPEN, "label": label}
