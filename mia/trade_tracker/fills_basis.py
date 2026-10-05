"""Single source for the user's personal P&L: legs, averages, realised / unrealised and day totals from FILLS.

R-083 / T-253 (trade-analysis F2): the Tracker used Kite's day-average buy/sell price, which blends every round trip
in a contract. On 5 Oct that showed closed P&L at 3.3x the true figure and the wrong sign on 2 legs. This module is
the ONE place those numbers are computed; the Tracker views, the Orchestrator Active-trades panel, Athena Personal
trades and the day summary all read it through the Tracker.

Definitions (documented in docs/PERSONAL_TRADES.md):
  * leg      one flat-to-flat run in one contract (exchange|tradingsymbol|product). A re-entry after the position
             went flat is a NEW leg with its own entry time and price. A fill that flips the sign closes the leg and
             opens the next with the remainder.
  * trade    a COMPLETED leg (status CLOSED). `trades` in a day summary counts completed legs only.
  * entry    a leg opened today (carried legs are not entries). `entries_today` is information against the
             configured max trades per day, never a block.
  * realised FIFO: each reducing fill is matched against the oldest open lots at their own prices.
  * open average = weighted average price of the lots still open (FIFO remainder); `first_entry_price` is the
             price of the leg's first fill (the level anchor, so adding size never moves stops or targets).
  * carried  opening quantity Kite reports as `overnight_quantity`, priced at the carry price. Kite gives only a
             blended net average, so the carry price is derived (see `carry_price`); when it cannot be derived it is
             None and every number that needs it is None ("—"), never 0.
Unknown stays unknown: any figure that needs an unknown input is None.
No broker call is made here; the module is pure.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BASIS = "FILLS_FIFO_V1"


def contract_key(row: dict) -> str:
    symbol = row.get("symbol") or row.get("tradingsymbol")
    return f"{row.get('exchange')}|{symbol}|{row.get('product')}"


def _num(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def carry_price(overnight_qty: int | None, net_average: float | None, day_fills: list[dict],
                flat_realised: float | None = None) -> tuple[float | None, str]:
    """Price of the carried quantity. Kite's net `average_price` is (carry x carry price + day opening-side value)
    / (carry + day opening-side quantity); the day fills are known, so the carry price is solved from it.
    With no day fills the net average IS the carry price. When the contract is flat Kite's net average is not
    usable, but its `realised` is the whole-contract result, so the carry price is solved from the value balance
    (`flat_realised`). Unsolvable -> (None, reason): the carried leg's figures stay unknown."""
    if not overnight_qty:
        return None, "NO_CARRY"
    carry = abs(overnight_qty)
    side = "BUY" if overnight_qty > 0 else "SELL"
    if flat_realised is not None:
        buys = sum(f["quantity"] * f["price"] for f in day_fills if f["side"] == "BUY")
        sells = sum(f["quantity"] * f["price"] for f in day_fills if f["side"] == "SELL")
        price = (sells - buys - flat_realised) / carry if side == "BUY" else (flat_realised - sells + buys) / carry
        return (round(price, 4), "DERIVED_FROM_KITE_REALISED") if price > 0 else (None, "CARRY_PRICE_UNKNOWN")
    if net_average is None or net_average <= 0:
        return None, "CARRY_PRICE_UNKNOWN"
    opening = [f for f in day_fills if f["side"] == side]
    if not opening:
        return net_average, "KITE_NET_AVERAGE_NO_DAY_FILLS"
    qty = sum(f["quantity"] for f in opening)
    value = sum(f["quantity"] * f["price"] for f in opening)
    price = (net_average * (carry + qty) - value) / carry
    return (round(price, 4), "DERIVED_FROM_KITE_NET_AVERAGE") if price > 0 else (None, "CARRY_PRICE_UNKNOWN")


def _new_leg(key: str, number: int, side: str) -> dict:
    return {"key": key, "leg_no": number, "side": side, "status": "OPEN", "carried": False,
            "entry_at": None, "exit_at": None, "first_entry_price": None, "opened_qty": 0, "_open_value": 0.0,
            "closed_qty": 0, "_close_value": 0.0, "max_quantity": 0, "realised": 0.0, "fills": 0,
            "carry_basis": None, "_lots": deque(), "_unknown": False}


def build_legs(fills: list[dict], carries: dict[str, dict] | None = None) -> dict[str, list[dict]]:
    """Legs per contract key from the day's fills (oldest first). `carries[key] = {"quantity": signed int,
    "price": float | None, "basis": str}` seeds the opening carried quantity."""
    by_key: dict[str, list[dict]] = {}
    for fill in sorted(fills, key=lambda f: (f["at"], str(f.get("trade_id")))):
        by_key.setdefault(contract_key(fill), []).append(fill)
    for key, carry in (carries or {}).items():
        by_key.setdefault(key, [])
    legs_by_key: dict[str, list[dict]] = {}
    for key, rows in by_key.items():
        legs: list[dict] = []
        leg: dict | None = None
        carry = (carries or {}).get(key)
        if carry and carry.get("quantity"):
            qty = int(carry["quantity"])
            leg = _new_leg(key, 1, "BUY" if qty > 0 else "SELL")
            leg.update(carried=True, carry_basis=carry.get("basis"), opened_qty=abs(qty), max_quantity=abs(qty))
            price = _num(carry.get("price"))
            if price is None:
                leg["_unknown"] = True
            else:
                leg["_open_value"], leg["first_entry_price"] = price * abs(qty), price
            leg["_lots"].append([abs(qty), price])
            legs.append(leg)
        for fill in rows:
            remaining, price, side = int(fill["quantity"]), float(fill["price"]), fill["side"]
            while remaining:
                if leg is None or leg["status"] == "CLOSED":
                    leg = _new_leg(key, len(legs) + 1, side)
                    leg["entry_at"] = fill["at"]
                    leg["first_entry_price"] = price
                    legs.append(leg)
                leg["fills"] += 1
                if side == leg["side"]:
                    leg["opened_qty"] += remaining
                    leg["_open_value"] += remaining * price
                    leg["_lots"].append([remaining, price])
                    held = sum(q for q, _ in leg["_lots"])
                    leg["max_quantity"] = max(leg["max_quantity"], held)
                    remaining = 0
                    continue
                sign = 1 if leg["side"] == "BUY" else -1
                while remaining and leg["_lots"]:
                    lot = leg["_lots"][0]
                    matched = min(remaining, lot[0])
                    if lot[1] is None:
                        leg["_unknown"] = True
                    else:
                        leg["realised"] += sign * (price - lot[1]) * matched
                    leg["closed_qty"] += matched
                    leg["_close_value"] += matched * price
                    lot[0] -= matched
                    remaining -= matched
                    if not lot[0]:
                        leg["_lots"].popleft()
                leg["exit_at"] = fill["at"]
                if not leg["_lots"]:
                    leg["status"] = "CLOSED"
        legs_by_key[key] = [_finish(leg) for leg in legs]
    return legs_by_key


def _finish(leg: dict) -> dict:
    lots = leg.pop("_lots")
    unknown = leg.pop("_unknown")
    open_value = leg.pop("_open_value")
    close_value = leg.pop("_close_value")
    open_qty = sum(q for q, _ in lots)
    priced = all(p is not None for _, p in lots)
    leg["open_quantity"] = open_qty
    leg["open_avg"] = round(sum(q * p for q, p in lots) / open_qty, 4) if open_qty and priced else None
    leg["entry_avg"] = round(open_value / leg["opened_qty"], 4) \
        if leg["opened_qty"] and not (unknown and leg["carried"]) else None
    leg["exit_avg"] = round(close_value / leg["closed_qty"], 4) if leg["closed_qty"] else None
    leg["realised"] = None if unknown else round(leg["realised"], 2)
    leg["realised_known"] = not unknown
    return leg


def unrealised(leg: dict, ltp: float | None) -> float | None:
    if leg["status"] != "OPEN" or ltp is None or leg.get("open_avg") is None:
        return 0.0 if leg["status"] == "CLOSED" else None
    sign = 1 if leg["side"] == "BUY" else -1
    return round(sign * (ltp - leg["open_avg"]) * leg["open_quantity"], 2)


def leg_pnl(leg: dict, ltp: float | None) -> dict:
    """Per-leg P&L: realised (FIFO), unrealised at `ltp`, total. None when an input is unknown."""
    un = unrealised(leg, ltp)
    realised = leg.get("realised")
    return {"realised": realised, "unrealised": un,
            "total": None if realised is None or un is None else round(realised + un, 2), "basis": BASIS}


def day_summary(items: list[dict], day: str, entries_limit: int | None = None) -> dict:
    """The one set of day numbers, computed from per-leg records (each carries status, realised, unrealised,
    carried, costs). trades = completed legs; entries_today = legs opened today (carried excluded) and is
    information against `entries_limit` (the configured max trades per day), never a block. A figure that needs an
    unknown leg figure is None."""
    closed = [i for i in items if i.get("status") == "CLOSED"]
    opened = [i for i in items if i.get("status") == "OPEN"]
    entries = [i for i in items if not i.get("carried")]
    parts = [i.get("realised") for i in items]
    realised = None if any(p is None for p in parts) else round(sum(parts), 2)
    un_parts = [i.get("unrealised") for i in opened]
    unreal = None if any(p is None for p in un_parts) else round(sum(un_parts), 2)
    closed_pnl = [i.get("realised") for i in closed]
    cost_parts = [i.get("costs") for i in closed]
    return {"date": day, "basis": BASIS, "trades": len(closed), "open_legs": len(opened),
            "entries_today": len(entries), "entries_limit": entries_limit,
            "entries_label": (f"{len(entries)} entries today (limit {entries_limit})" if entries_limit else None),
            "wins": sum(1 for p in closed_pnl if p is not None and p > 0),
            "losses": sum(1 for p in closed_pnl if p is not None and p < 0),
            "realised": realised, "unrealised": unreal,
            "total": None if realised is None or unreal is None else round(realised + unreal, 2),
            "costs": None if not closed or any(c is None for c in cost_parts) else round(sum(cost_parts), 2),
            "note": "gross, FIFO from fills; trade = a completed leg; unknown figures are null (shown as a dash)"}


def parse_fill(raw: dict) -> dict | None:
    """Athena trade-journal fill -> internal fill (None when it is unusable; never guessed)."""
    try:
        quantity, price = int(raw["quantity"]), float(raw["price"])
        side = raw["side"]
        at = datetime.fromisoformat(str(raw["at"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        return None
    if quantity <= 0 or price <= 0 or side not in ("BUY", "SELL") or raw.get("exchange") is None:
        return None
    return {"trade_id": str(raw.get("trade_id")), "symbol": raw.get("symbol"), "exchange": raw.get("exchange"),
            "product": raw.get("product"), "side": side, "quantity": quantity, "price": price,
            "at": at.astimezone(timezone.utc).isoformat()}
