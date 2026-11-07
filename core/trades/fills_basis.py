"""Single source for the user's personal P&L: legs, averages, realised / unrealised and day totals from FILLS.

R-083 / T-253 (trade-analysis F2): the Tracker used Kite's day-average buy/sell price, which blends every round trip
in a contract. On 5 Oct that showed closed P&L at 3.3x the true figure and the wrong sign on 2 legs. This module is
the ONE place those numbers are computed; the Tracker views, the Orchestrator Active-trades panel, the server Personal
trades and the day summary all read it through the Tracker.

Definitions (documented in docs/ARCHITECTURE.md section 11, Personal trades):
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
from datetime import datetime, timezone

import option_charges

BASIS = "FILLS_FIFO_V1"
CARRY_FROM_KITE_PNL = "DERIVED_FROM_KITE_PNL"
# Retired 8 Oct 2026: solved from Kite's `realised`, which is 0.0 on flat NFO rows (false 0 P&L). Records with this
# basis are recomputed by the Tracker's repair pass (personal_trades._backfill_closed).
RETIRED_CARRY_BASES = ("DERIVED_FROM_KITE_REALISED",)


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
                flat_pnl: float | None = None) -> tuple[float | None, str]:
    """Price of the carried quantity. Kite's net `average_price` is (carry x carry price + day opening-side value)
    / (carry + day opening-side quantity); the day fills are known, so the carry price is solved from it.
    With no day fills the net average IS the carry price. When the contract is flat Kite's net average is 0 and not
    usable, but the flat net row's `pnl` ("Net returns on the position", https://kite.trade/docs/connect/v3/portfolio/
    read 8 Oct 2026) is the whole-contract result, so the carry price is solved from the value balance (`flat_pnl`).
    Kite's `realised` ("Realised intraday returns") is NOT used: on the live account (8 Oct 2026) it was 0.0 on every
    flat NFO NRML row while `pnl` equalled the fills result (e.g. flat 22500 PE: pnl -461.5 = (160 - 167.1) x 65,
    realised 0.0), so solving from it set the carry price to the exit price and showed a false 0 P&L.
    Unsolvable -> (None, reason): the carried leg's figures stay unknown."""
    if not overnight_qty:
        return None, "NO_CARRY"
    carry = abs(overnight_qty)
    side = "BUY" if overnight_qty > 0 else "SELL"
    if flat_pnl is not None:
        buys = sum(f["quantity"] * f["price"] for f in day_fills if f["side"] == "BUY")
        sells = sum(f["quantity"] * f["price"] for f in day_fills if f["side"] == "SELL")
        price = (sells - buys - flat_pnl) / carry if side == "BUY" else (flat_pnl - sells + buys) / carry
        return (round(price, 4), CARRY_FROM_KITE_PNL) if price > 0 else (None, "CARRY_PRICE_UNKNOWN")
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
            "carry_basis": None, "_lots": deque(), "_unknown": False, "_orders": {}, "_orders_open": {},
            "_orders_close": {}, "_fill_list": [], "booked": []}


# Order evidence a fill may carry (T-391.BE3). Kite's /trades response has none of these (Kite Connect v3 docs,
# https://kite.trade/docs/connect/v3/orders/ read 8 Oct 2026: trades carry trade_id, order_id, exchange_order_id,
# tradingsymbol, exchange, instrument_token, transaction_type, product, average_price, filled and the timestamps);
# they are kept only when a caller joins them from the order book.
_ORDER_EVIDENCE = ("placed_by", "user_id")


def _fill_row(fill: dict, qty: int, effect: str) -> dict:
    """One Kite fill (or the part of it that belongs to this leg, when a fill flips the position) for the leg's
    fills table (T-391.BE1). `effect` OPEN adds to the leg, CLOSE reduces it."""
    row = {"time": fill["at"], "side": fill["side"], "qty": qty, "price": float(fill["price"]),
           "trade_id": None if fill.get("trade_id") is None else str(fill.get("trade_id")),
           "order_id": fill.get("order_id"), "effect": effect}
    for name in _ORDER_EVIDENCE:
        if fill.get(name):
            row[name] = str(fill[name])
    return row


def _order_key(fill: dict) -> str:
    """Brokerage is charged per EXECUTED ORDER: partial fills of one order share its order_id. A fill without an
    order_id counts as its own order (an upper bound on brokerage, never a lower one)."""
    return str(fill.get("order_id") or f"fill:{fill.get('trade_id')}")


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
            lots = carry.get("lots")
            if lots:
                # T-2809: the carried quantity as its own entry fills of earlier sessions (``carried_entries``: the
                # FIFO remainder, each lot at its fill's price, listed with its session), so today's exits are FIFO
                # against them like any leg's; each entry order is its own order (brokerage is per order)
                for lot in lots:
                    lot_qty, lot_price = int(lot["qty"]), float(lot["price"])
                    leg["_lots"].append([lot_qty, lot_price])
                    leg["_open_value"] += lot_qty * lot_price
                    okey = "carry:" + _order_key(lot["row"])
                    leg["_orders"][okey] = (leg["_orders"].get(okey) or 0.0) + lot_qty * lot_price
                    leg["_orders_open"][okey] = leg["_orders"][okey]
                    leg["_fill_list"].append(dict(lot["row"]))
                leg["first_entry_price"] = _num(carry.get("first_entry_price")) or float(lots[0]["price"])
            else:
                price = _num(carry.get("price"))
                if price is None:
                    leg["_unknown"] = True
                else:
                    leg["_open_value"], leg["first_entry_price"] = price * abs(qty), price
                leg["_lots"].append([abs(qty), price])
                # the carried quantity was bought/sold in an earlier session: one order of its value (assumed)
                leg["_orders"]["carry"] = None if price is None else price * abs(qty)
                leg["_orders_open"]["carry"] = leg["_orders"]["carry"]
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
                okey = _order_key(fill)
                if side == leg["side"]:
                    leg["_fill_list"].append(_fill_row(fill, remaining, "OPEN"))
                    leg["_orders"][okey] = (leg["_orders"].get(okey) or 0.0) + remaining * price
                    leg["_orders_open"][okey] = (leg["_orders_open"].get(okey) or 0.0) + remaining * price
                    leg["opened_qty"] += remaining
                    leg["_open_value"] += remaining * price
                    leg["_lots"].append([remaining, price])
                    held = sum(q for q, _ in leg["_lots"])
                    leg["max_quantity"] = max(leg["max_quantity"], held)
                    remaining = 0
                    continue
                sign = 1 if leg["side"] == "BUY" else -1
                before = remaining
                gain: float | None = 0.0   # T-3089: what this exit fill booked (None: a lot it closed has no known price)
                while remaining and leg["_lots"]:
                    lot = leg["_lots"][0]
                    matched = min(remaining, lot[0])
                    if lot[1] is None:
                        leg["_unknown"] = True
                        gain = None
                    else:
                        leg["realised"] += sign * (price - lot[1]) * matched
                        gain = None if gain is None else gain + sign * (price - lot[1]) * matched
                    leg["closed_qty"] += matched
                    leg["_close_value"] += matched * price
                    lot[0] -= matched
                    remaining -= matched
                    leg["_orders"][okey] = (leg["_orders"].get(okey) or 0.0) + matched * price
                    leg["_orders_close"][okey] = (leg["_orders_close"].get(okey) or 0.0) + matched * price
                    if not lot[0]:
                        leg["_lots"].popleft()
                leg["_fill_list"].append(_fill_row(fill, before - remaining, "CLOSE"))
                leg["booked"].append({"at": fill["at"], "realised": gain, "order": okey})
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
    orders = leg.pop("_orders")
    opens, closes = leg.pop("_orders_open"), leg.pop("_orders_close")
    # T-391.BE1: each Kite fill of this leg (oldest first), the same fills the figures above are built from. The
    # carried quantity is not a fill of today: listed only when its own entry fills are known (T-2809: rows with
    # ``carried`` and their ``session``), else not listed (`carried` says so).
    leg["fill_list"] = leg.pop("_fill_list")
    leg["fill_count"] = len(leg["fill_list"])
    # value of each executed order in this leg (brokerage is per order; a capped-% tariff needs each order's value)
    leg["order_values"] = None if any(v is None for v in orders.values()) else [round(v, 2) for v in orders.values()]
    # T-400 (review M1): the same split by side of the leg, for the day facts of an OPEN leg (entry charges paid,
    # partial-exit charges). The carried quantity's order was placed in an earlier session: it is not a charge of today.
    today_opens = {k: v for k, v in opens.items() if not str(k).startswith("carry")}
    leg["entry_order_values"] = (None if any(v is None for v in today_opens.values())
                                 else [round(v, 2) for v in today_opens.values()])
    leg["entry_value_today"] = round(sum(today_opens.values()), 4) if leg["entry_order_values"] is not None else None
    leg["exit_order_values"] = [round(v, 2) for v in closes.values()]
    leg["exit_value"] = round(close_value, 4)
    side_values = (open_value, close_value) if leg["side"] == "BUY" else (close_value, open_value)
    leg["buy_value"], leg["sell_value"] = (None, None) if unknown else (round(side_values[0], 4), round(side_values[1], 4))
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


# T-539: today's P&L of a leg (Kite's day / M2M view) next to the since-entry figure above. Kite Connect v3,
# https://kite.trade/docs/connect/v3/portfolio/ (read 9 Oct 2026): m2m = "Mark to market returns (computed based on the
# last close and the last traded price)", close_price = "Closing price of the instrument from the last trading day",
# overnight_quantity = "Quantity held previously and carried forward over night". So for today a carried quantity is
# valued at the previous session's close, not at its entry price (docs/reviews/2026-10/t539-day-pnl-basis.md).
PNL_SINCE_ENTRY_BASIS = "SINCE_ENTRY_FILLS_FIFO_V1"
PNL_TODAY_CARRY_BASIS = "TODAY_CARRY_AT_PREV_CLOSE_FILLS_FIFO_V1"
PNL_TODAY_OPENED_BASIS = "TODAY_OPENED_TODAY_FILLS_FIFO_V1"
PREV_CLOSE_SOURCE = "KITE_POSITIONS_CLOSE_PRICE"


def today_figures(side: str | None, status: str | None, realised: float | None, unrealised: float | None,
                  carried: bool, carry_day: dict | None) -> dict:
    """Today's realised / unrealised / total of one leg. A leg opened today: identical to the since-entry figures.
    A carried leg: the carried quantity is marked from the previous close instead of its entry (carry) price, i.e.
    pnl_today = today's sells - (carried qty x prev close + today's buys) + open qty x LTP (BUY side; mirrored for
    SELL). Since FIFO closes the carried lot first, the adjustment sign x (carry price - prev close) applies to the
    carried quantity closed today (realised) and to the carried quantity still open (unrealised).
    `carry_day` = {"quantity", "carry_price", "prev_close", "closed_quantity", "reason"}. Unknown input -> None + reason,
    never a guess."""
    def out(r, u, basis, reason=None):
        total = None if r is None or u is None else round(r + u, 2)
        return {"realised_today": r, "unrealised_today": u, "pnl_today": total, "pnl_today_basis": basis,
                "pnl_today_reason": reason if total is None else None}
    unreal = 0.0 if status == "CLOSED" else unrealised
    if not carried:
        return out(realised, unreal, PNL_TODAY_OPENED_BASIS, "since-entry figure unknown")
    cd = carry_day or {}
    price, close = _num(cd.get("carry_price")), _num(cd.get("prev_close"))
    qty = abs(int(_num(cd.get("quantity")) or 0))
    reason = ("carried leg recorded before the day basis was kept (T-539)" if not carry_day
              else cd.get("reason") or "previous session close unknown (Kite close_price missing)" if close is None
              else "carry price unknown" if price is None or not qty
              else "since-entry figure unknown" if realised is None or unreal is None else None)
    if reason:
        return out(None, None, PNL_TODAY_CARRY_BASIS, reason)
    closed = qty if status == "CLOSED" else min(qty, abs(int(_num(cd.get("closed_quantity")) or 0)))
    sign = 1 if side == "BUY" else -1
    closed_cost, open_cost = carry_costs(cd, closed)
    return out(round(realised + sign * (closed_cost - close * closed), 2),
               round(unreal + sign * (open_cost - close * (qty - closed)), 2), PNL_TODAY_CARRY_BASIS)


def carry_costs(carry_day: dict, closed: int) -> tuple[float, float]:
    """T-2810: the entry cost of the carried units closed today and of those still open. FIFO closes the oldest
    carried lot first, so with the carried quantity's own entry lots (``carry_day['lots']``, T-2809) the closed units
    are priced lot by lot; a partly closed carried leg no longer prices both parts at the lots' single average. Without
    lots (or lots that do not add up to the carried quantity) both parts use ``carry_price`` as before."""
    qty = abs(int(_num(carry_day.get("quantity")) or 0))
    price = float(carry_day["carry_price"])
    lots = [(int(l["qty"]), float(l["price"])) for l in carry_day.get("lots") or []
            if _num(l.get("qty")) and _num(l.get("price")) is not None]
    if not lots or sum(q for q, _ in lots) != qty:
        return price * closed, price * (qty - closed)
    closed_cost, left = 0.0, closed
    for q, p in lots:
        take = min(q, left)
        closed_cost, left = closed_cost + take * p, left - take
    total = sum(q * p for q, p in lots)
    return closed_cost, total - closed_cost


CHARGE_PARTS = ("brokerage", "stt", "exchange", "sebi", "ipft", "stamp_duty", "gst", "dp")


def _bse_txn(kind: str | None, tradingsymbol: str | None, cfg: dict) -> float | None:
    """T-295: BSE (BFO) exchange transaction charge in percent from costs.yaml bse_fo (BSE notice 20240927-37), via the
    one charges module (T-955: a missing bse_fo rate is None, never 0). Option legs never reach the tariff path."""
    return option_charges.txn_pct(cfg, "BFO", tradingsymbol, "FUTURE" if kind == "FUTURE" else "OPTION")


bse_txn_pct = _bse_txn   # public name kept for callers; the selection lives in option_charges.txn_pct (T-955)


def _tariff(kind: str | None, product: str | None, cfg: dict, exchange: str | None = None,
            tradingsymbol: str | None = None) -> tuple[str, dict] | None:
    """The costs.yaml block for a leg, normalised to one shape. None: segment not modelled (net stays unknown).
    A BFO leg (BSE F&O) takes the BSE transaction charge; every other part is the same statutory/broker rate."""
    found = _nse_tariff(kind, product, cfg)
    if found is None or str(exchange or "").upper() != "BFO" or kind != "FUTURE":
        return found
    txn = _bse_txn(kind, tradingsymbol, cfg)
    if txn is None:
        return None             # a BFO leg without a BSE rate stays unknown rather than borrowing the NSE charge
    segment, t = found
    return "BSE_FO_FUTURES", {**t, "txn": txn}


def _nse_tariff(kind: str | None, product: str | None, cfg: dict) -> tuple[str, dict] | None:
    if kind == "OPTION":   # T-955: option legs use option_charges (see charges), not a tariff copy
        return None
    block = {"FUTURE": "futures"}.get(kind or "") or (
        ("equity_intraday" if str(product).upper() == "MIS" else "equity_delivery" if str(product).upper() == "CNC"
         else None) if kind == "EQUITY" else None)
    raw = cfg.get(block) if block else None
    if not isinstance(raw, dict):
        return None
    brk = raw.get("brokerage") or {}
    return block.upper(), {
        "pct_per_order": float(brk.get("pct_per_order", 0.0)), "cap": float(brk.get("cap_rupees_per_order", 0.0)),
        "stt_sell": float(raw.get("stt_sell_pct", 0.0)), "stt_buy": float(raw.get("stt_buy_pct", 0.0)),
        "txn": float(raw.get("nse_txn_pct", 0.0)), "ipft_crore": float(raw.get("ipft_rupees_per_crore", 0.0)),
        "sebi_crore": float(raw.get("sebi_rupees_per_crore", 0.0)), "stamp_buy": float(raw.get("stamp_buy_pct", 0.0)),
        "dp_per_sell": float(raw.get("dp_rupees_per_sell", 0.0)), "gst": float(raw.get("gst_pct", 0.0))}


def charges(kind: str | None, product: str | None, buy_value: float | None, sell_value: float | None,
            order_values: list[float] | None, cfg: dict | None, orders_basis: str = "FILLS_ORDER_IDS",
            exchange: str | None = None, tradingsymbol: str | None = None) -> dict:
    """Broker + statutory charges of ONE completed leg from config/costs.yaml (zerodha.com/charges), contract-note
    style: each part rounded to paise, total = sum of the rounded parts (so the hover breakdown adds up exactly).

    Actual fills already contain the spread, so NO slippage is added here (the backtest's ``costs_for`` adds a
    modelled slippage; using it on real fills overstated the charges: the 6 Oct "net does not match" report).
    Brokerage is per executed order (partial fills of one order = one order). Unknown input -> total None + reason."""
    if cfg is None:
        return {"total": None, "reason": "costs config unavailable"}
    if buy_value is None or sell_value is None or not order_values:
        return {"total": None, "reason": "fills (order values) unknown for this leg"}
    if kind == "OPTION":   # T-955: the one option charges formula (same rates, venue and rounding as planning)
        opt = option_charges.charges(buy_value, sell_value, cfg, len(order_values), exchange, tradingsymbol)
        if opt is None:
            return {"total": None, "reason": "costs.yaml option rates incomplete or exchange unknown for this leg"}
        parts = {k: opt[k] for k in option_charges.PARTS}
        return {"total": opt["total"], **parts, "dp": 0.0, "orders": len(order_values), "orders_basis": orders_basis,
                "buy_value": round(buy_value, 2), "sell_value": round(sell_value, 2),
                "segment": "BSE_FO_OPTIONS" if opt["venue"] == "BSE" else "NSE_FO_OPTIONS",
                "config_version": cfg.get("config_version"), "slippage": "not added (actual fill prices)"}
    tariff = _tariff(kind, product, cfg, exchange, tradingsymbol)
    if tariff is None:
        return {"total": None, "reason": f"costs.yaml has no tariff for {kind or 'this instrument'} {product or ''}".strip()}
    segment, t = tariff
    turnover = buy_value + sell_value
    brokerage = sum(min(v * t["pct_per_order"] / 100.0, t["cap"]) for v in order_values)
    exchange = turnover * t["txn"] / 100.0
    sebi = turnover * t["sebi_crore"] / 1e7
    ipft = turnover * t["ipft_crore"] / 1e7
    raw = {"brokerage": brokerage, "stt": sell_value * t["stt_sell"] / 100.0 + buy_value * t["stt_buy"] / 100.0,
           "exchange": exchange, "sebi": sebi, "ipft": ipft, "stamp_duty": buy_value * t["stamp_buy"] / 100.0,
           "gst": (brokerage + exchange + sebi + ipft) * t["gst"] / 100.0,
           "dp": t["dp_per_sell"] if sell_value and t["dp_per_sell"] else 0.0}
    parts = {k: round(v, 2) for k, v in raw.items()}
    return {"total": round(sum(parts.values()), 2), **parts, "orders": len(order_values), "orders_basis": orders_basis,
            "buy_value": round(buy_value, 2), "sell_value": round(sell_value, 2), "segment": segment,
            "config_version": cfg.get("config_version"), "slippage": "not added (actual fill prices)"}


def leg_charges(pos: dict, cfg: dict | None) -> dict:
    """Charges of a stored CLOSED leg record. Records written before order values were kept fall back to one order
    per side (labelled), from the leg's entry/exit averages x closed quantity."""
    if pos.get("realised") is None:
        return {"total": None, "reason": "entry, exit or quantity unknown (no fills for this leg)"}
    values, basis = pos.get("order_values"), "FILLS_ORDER_IDS"
    buy, sell = _num(pos.get("buy_value")), _num(pos.get("sell_value"))
    if not values or buy is None or sell is None:
        entry, exit_ = _num(pos.get("entry_price")), _num(pos.get("exit_price"))
        qty = abs(_num(pos.get("closed_quantity")) or _num(pos.get("quantity")) or 0)
        if entry is None or exit_ is None or not qty:
            return {"total": None, "reason": "entry, exit or quantity unknown"}
        open_v, close_v = entry * qty, exit_ * qty
        buy, sell = (open_v, close_v) if pos.get("side") == "BUY" else (close_v, open_v)
        values, basis = [open_v, close_v], "ASSUMED_ONE_ORDER_PER_SIDE"
    return charges(pos.get("kind"), pos.get("product"), buy, sell, values, cfg, basis,
                   exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"))


CHARGES_TODAY_ONLY = "TODAY_ORDERS_ONLY"
CHARGES_OPENED_TODAY = "WHOLE_LEG_OPENED_TODAY"
CHARGES_INCL_CARRY = "INCLUDES_CARRIED_LOT_EARLIER_ORDER"


def today_leg_charges(pos: dict, cfg: dict | None, carried: bool) -> dict:
    """T-539 (user 9 Oct: the day figures are on TODAY's basis): charges of a CLOSED leg paid TODAY. A leg opened
    today: its whole charges (`leg_charges`). A carried leg: only the orders in today's fill list (the carried lot's
    buy/sell order was placed, and charged, in an earlier session). When today's fills are not stored the whole-leg
    charges are kept and `scope` says they include the carried lot's earlier order."""
    if not carried:
        return {**leg_charges(pos, cfg), "scope": CHARGES_OPENED_TODAY}
    rows = pos.get("fill_list")
    # T-2809 put the carried lot's own entry fills in the list; they were charged on their own day (6 Nov: IDFC +33.97)
    rows = [row for row in rows if not row.get("carried")] if isinstance(rows, list) else None
    if pos.get("realised") is None or not rows:
        return {**leg_charges(pos, cfg), "scope": CHARGES_INCL_CARRY,
                "scope_reason": "today's fills are not stored for this leg: charges include the carried lot's "
                                "earlier-session order"}
    orders, buy, sell = _order_split(rows)
    ch = charges(pos.get("kind"), pos.get("product"), buy, sell, [round(v, 2) for v in orders.values()], cfg,
                 "FILLS_ORDER_IDS_TODAY", exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"))
    return {**ch, "scope": CHARGES_TODAY_ONLY}


# T-3089 (owner 6 Nov: each calendar day shows the P&L BOOKED that day after costs; every sell on its own day, part-sales
# included): the day's exits from the leg engine above (`build_legs`, the one realised calculation, FIFO, carried lots
# from their own fills) and the charges of that day's orders (the one `charges` formula). No figure here is a second
# P&L: `build_legs` only says on which fill each rupee of a leg's `realised` was booked.
BOOKED_BASIS = ("every sell on its own day against its buy (first bought first sold, a leg carried in at its own buy "
                "fills), minus the charges of that day's orders (config/costs.yaml, an estimate, not the contract note)")


def _order_split(rows: list[dict]) -> tuple[dict[str, float], float, float]:
    """Fill rows -> value per executed order (partial fills of one order = one order), buy value, sell value."""
    orders: dict[str, float] = {}
    buy = sell = 0.0
    for f in rows:
        value = float(f["qty"]) * float(f["price"])
        key = str(f.get("order_id") or f"fill:{f.get('trade_id')}")
        orders[key] = orders.get(key, 0.0) + value
        if f.get("side") == "BUY":
            buy += value
        else:
            sell += value
    return orders, buy, sell


def _booked_segments(rows: list[dict], evidence: list[tuple], session_of) -> list[tuple[list[dict], dict | None]]:
    """One contract's stored fills as runs the FIFO can trust: (fills, carried quantity at the run's start or None).
    ``evidence``: (day, signed quantity, price) Kite carried into ``day`` by the leg records. Where the stored fills add
    up to that quantity they prove it (no seed, the carried lots keep their own fills); where they do not (the entry is
    before the store began, a capture missed fills) a new run starts on that day from the recorded quantity and price."""
    segments, carry, start = [], None, ""
    for day, quantity, price in sorted(evidence, key=lambda e: e[0]):
        before = [f for f in rows if start <= session_of(f["at"]) < day]
        if (carry or {}).get("quantity", 0) + sum(_signed(f) for f in before) == quantity:
            continue
        segments.append((before, carry))
        carry, start = {"quantity": quantity, "price": price, "basis": "RECORDED_CARRY_PRICE"}, day
    segments.append(([f for f in rows if start <= session_of(f["at"])], carry))
    return segments


def _leg_day_charges(leg: dict, session_of, kind: str | None, product: str | None, exchange: str | None,
                     symbol: str | None, cfg: dict | None, square_off_cfg: dict | None) -> dict[str, float | None]:
    """Per session, the charges of this leg's orders of that session (a carried lot's earlier order is not one of them)
    plus Zerodha's square-off charge on a broker exit; None when a part is unknown."""
    by_day: dict[str, list[dict]] = {}
    for row in leg["fill_list"]:
        if not row.get("carried"):
            by_day.setdefault(session_of(row["time"]), []).append(row)
    out: dict[str, float | None] = {}
    for day, rows in by_day.items():
        orders, buy, sell = _order_split(rows)
        total = charges(kind, product, buy, sell, [round(v, 2) for v in orders.values()], cfg, "FILLS_ORDER_IDS_DAY",
                        exchange=exchange, tradingsymbol=symbol).get("total")
        rms = square_off_charge(exit_source(rows, product), square_off_cfg)
        extra = 0.0 if rms is None else rms.get("total")
        out[day] = None if total is None or extra is None else round(total + extra, 2)
    return out


def booked_by_day(fills: list[dict], session_of, kinds: dict[str, str] | None = None, cfg: dict | None = None,
                  square_off_cfg: dict | None = None, evidence: dict[str, list[tuple]] | None = None,
                  unusable: dict[str, int] | None = None) -> dict[str, dict]:
    """Per session, from the stored fills (oldest session the store holds onwards, so a carried leg's lots are its own
    fills): gross booked, charges of the day's orders, the sell orders and part-sales (a leg still open after that
    day), ``n_unpriced`` (an exit whose lot price is unknown, or an unusable stored fill: its known neighbours still
    count) and ``sold`` (the contracts "symbol|product" with an exit that day). Pure; ``session_of(iso time)`` -> day."""
    by_key: dict[str, list[dict]] = {key: [] for key in evidence or {}}
    for fill in fills:
        by_key.setdefault(contract_key(fill), []).append(fill)
    days: dict[str, dict] = {}

    def cell(day: str) -> dict:
        return days.setdefault(day, {"gross": 0.0, "charges": 0.0, "n_sells": 0, "n_part_sales": 0, "n_unpriced": 0,
                                     "n_charges_unknown": 0, "sold": set()})
    for key, rows in by_key.items():
        exchange, symbol, product = key.split("|")
        for run, carry in _booked_segments(rows, (evidence or {}).get(key) or [], session_of):
            for leg in build_legs(run, {key: carry} if carry else None).get(key) or []:
                orders: dict[str, set] = {}
                for exit_ in leg["booked"]:
                    day = session_of(exit_["at"])
                    orders.setdefault(day, set()).add(exit_["order"])
                    if exit_["realised"] is None:
                        cell(day)["n_unpriced"] += 1
                    else:
                        cell(day)["gross"] += exit_["realised"]
                final = session_of(leg["exit_at"]) if leg["status"] == "CLOSED" else None
                for day, placed in orders.items():
                    cell(day)["n_sells"] += len(placed)
                    cell(day)["n_part_sales"] += day != final
                    cell(day)["sold"].add(f"{symbol}|{product}")
                paid = _leg_day_charges(leg, session_of, (kinds or {}).get(key), product, exchange, symbol, cfg,
                                        square_off_cfg)
                for day, total in paid.items():
                    if total is None:
                        cell(day)["n_charges_unknown"] += 1
                    else:
                        cell(day)["charges"] += total
    for day, count in (unusable or {}).items():
        if count:
            cell(day)["n_unpriced"] += count
    for one in days.values():
        one.update(gross=round(one["gross"], 2), charges=round(one["charges"], 2))
    return days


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
    costs = None if not closed or any(c is None for c in cost_parts) else round(sum(cost_parts), 2)
    closed_gross = None if any(p is None for p in closed_pnl) else round(sum(closed_pnl), 2)
    breakdown = None
    if costs is not None and all(isinstance(i.get("charges"), dict) for i in closed):
        # T-620: + "square_off" (Zerodha's charge on a broker exit), part of the contract's charges_today
        breakdown = {k: round(sum(i["charges"].get(k) or 0.0 for i in closed), 2)
                     for k in CHARGE_PARTS + ("square_off",)}
    return {"date": day, "basis": BASIS, "trades": len(closed), "open_legs": len(opened),
            "entries_today": len(entries), "entries_limit": entries_limit,
            "entries_label": (f"{len(entries)} entries today (limit {entries_limit})" if entries_limit else None),
            "wins": sum(1 for p in closed_pnl if p is not None and p > 0),
            "losses": sum(1 for p in closed_pnl if p is not None and p < 0),
            "realised": realised, "unrealised": unreal,
            "total": None if realised is None or unreal is None else round(realised + unreal, 2),
            "costs": costs,
            # closed legs only: gross realised, charges (costs.yaml, per executed order) and net = gross - charges
            "closed_gross": closed_gross, "closed_net": None if closed_gross is None or costs is None
            else round(closed_gross - costs, 2), "charges_breakdown": breakdown,
            "note": "gross, FIFO from fills; trade = a completed leg; unknown figures are null (shown as a dash)"}


# T-2113 (owner 28 Oct: "My day net is showing wrong values"): THE day net, the one figure Dashboard "My day, net",
# Trades "Net today" and the Desk read. Before, each screen summed only the CLOSED legs' net_today (Dashboard from the
# monitor rows, Trades / Desk from day.closed_net), so an open leg's P&L and the charges already paid on its entry
# orders were missing: 28 Oct showed -2,472.37 while the account's day was -13,222.50 before charges.
# V2 (owner 29 Oct ~16:00: "I am seeing 19603 as my P&L ... the values are wrong on the board"): the owner reads Kite's
# positions P&L, which is since-entry. V1 marked a carried leg from the previous session close (Kite's M2M view:
# 27,909.40 gross on 29 Oct against Kite's 19,603.15). The headline is now each leg's gross_since_entry (realised +
# unrealised from the leg's own entry, FIFO from fills; directional, so a short leg is right as it is) minus today's
# charges; the M2M move stays a separate, labelled figure (`m2m`), never mixed into the headline.
# T-3177 (owner 7 Nov 07:15: Kite +29,073 against Open P&L +1.18 L after Kite's morning reset): Kite's book holds what was
# booked since its last reset plus open quantity x (LTP - average), so the headline adds each leg's `book_gross`
# (pnl_contract), which leaves out money a carried leg booked in an earlier session; `open_gross` is open quantity x
# (LTP - average) alone and `closed_gross` everything booked in this book: closed legs and part exits of open legs.
DAY_NET_VERSION = "DAY_NET_V2"
DAY_NET_BASIS = ("Kite positions P&L minus today's charges: every leg closed today or open now (carried or not), booked "
                 "today + open P&L at the latest price, FIFO from the leg's own entry fills; money booked in an earlier "
                 "session stays out (Kite's book no longer holds it); charges paid today (closed legs: charges_today incl. a square-off charge; open legs: today's entry "
                 "and partial-exit orders)")
DAY_NET_M2M_LABEL = "today's move from the previous close"
DAY_NET_M2M_BASIS = ("today's move from the previous close (Kite's day / M2M view): realised today + open P&L today, "
                     "a carried quantity marked from the previous session close; before charges; not the day net")
# plain words: the Trades drawer shows this line as it is (no "Tracker" service name on screen)
DAY_NET_SOURCE = ("your trade record: your Kite fills (oldest fills closed first), the latest Kite price of each open "
                  "leg, charges from config/costs.yaml (estimate, not the broker contract note)")


def day_net(legs: list[dict]) -> dict:
    """The day's net over today's legs (pure). Each leg: {"name", "status", "book_gross", "open_pnl" (open legs),
    "book_reason", "realised_today", "unrealised_today", "reason" (today figures), "charges_today", "charges_reason"}.
    The headline `value` = sum of book_gross - sum of charges_today; `gross` = `closed_gross` (booked) + `open_gross`
    (open quantity x (LTP - average)). An unknown figure or charge makes it None with the legs' reasons (fail closed,
    never the M2M figure in its place). `m2m` = the sum of the legs' today figures (realised_today + unrealised_today),
    reported on its own with its own reason when unknown. A closed leg's unrealised_today is 0; an open leg's
    charges_today are the charges of today's orders already executed (its exit is not paid yet)."""
    def total(key: str, status: str | None = None) -> float | None:
        parts = [leg.get(key) for leg in legs if status is None or leg.get("status") == status]
        return None if any(p is None for p in parts) else round(sum(parts), 2)

    def name(leg: dict) -> str:
        return leg.get("name") or "a leg"
    unknown = [f"{name(leg)}: {leg.get('book_reason') or 'P&L unknown'}" for leg in legs
               if leg.get("book_gross") is None]
    unknown += [f"{name(leg)}: {leg.get('charges_reason') or leg.get('reason') or 'charges unknown'}" for leg in legs
                if leg.get("charges_today") is None]
    gross, charges_all = total("book_gross"), total("charges_today")
    open_gross = total("open_pnl", "OPEN")
    net = None if unknown or gross is None or charges_all is None else round(gross - charges_all, 2)
    m_unknown = [f"{name(leg)}: {leg.get('reason') or 'figure unknown'}" for leg in legs
                 if leg.get("realised_today") is None or leg.get("unrealised_today") is None]
    m_real, m_unreal = total("realised_today"), total("unrealised_today")
    m_gross = None if m_real is None or m_unreal is None else round(m_real + m_unreal, 2)
    return {"version": DAY_NET_VERSION, "value": net, "gross": gross,
            "closed_gross": None if gross is None or open_gross is None else round(gross - open_gross, 2),
            "open_gross": open_gross,
            "charges": charges_all, "charges_closed": total("charges_today", "CLOSED"),
            "charges_open": total("charges_today", "OPEN"), "legs": len(legs),
            "open_legs": sum(1 for leg in legs if leg.get("status") == "OPEN"),
            "reason": "; ".join(unknown[:3]) if net is None else None,
            "m2m": {"label": DAY_NET_M2M_LABEL, "gross": m_gross, "realised": m_real, "unrealised": m_unreal,
                    "reason": "; ".join(m_unknown[:3]) if m_gross is None else None, "basis": DAY_NET_M2M_BASIS},
            "basis": DAY_NET_BASIS, "source": DAY_NET_SOURCE}


def parse_fill(raw: dict) -> dict | None:
    """The server trade-journal fill -> internal fill (None when it is unusable; never guessed)."""
    try:
        quantity, price = int(raw["quantity"]), float(raw["price"])
        side = raw["side"]
        at = datetime.fromisoformat(str(raw["at"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        return None
    if quantity <= 0 or price <= 0 or side not in ("BUY", "SELL") or raw.get("exchange") is None:
        return None
    out = {"trade_id": str(raw.get("trade_id")), "order_id": str(raw["order_id"]) if raw.get("order_id") else None,
           "symbol": raw.get("symbol"), "exchange": raw.get("exchange"),
           "product": raw.get("product"), "side": side, "quantity": quantity, "price": price,
           "at": at.astimezone(timezone.utc).isoformat()}
    for name in _ORDER_EVIDENCE:   # only when the journal joined them from the order book (T-391.BE3)
        if raw.get(name):
            out[name] = str(raw[name])
    return out


# T-2809: the carry price of a carried leg from its own entry fills in the server's stored broker fills
STORED_CARRY_BASIS = "STORED_SESSION_FILLS_FIFO_V1"


def _signed(fill: dict) -> int:
    return int(fill["quantity"]) if fill["side"] == "BUY" else -int(fill["quantity"])


def carried_entries(sessions: list[tuple[str, list[dict | None]]], key: str, overnight: int) -> dict:
    """T-2809: the entry fills of the quantity Kite carried overnight in contract ``key`` (signed ``overnight``), from
    the server's stored broker fills of the sessions before the read's day (``sessions``: (session, parsed fills),
    NEWEST first). Kite's GET /trades is "all executed trades for the day" (https://kite.trade/docs/connect/v3/orders/,
    retrieved 2026-11-05), so an earlier session's entry is only in the store.

    The leg's start is proven by the fills, never assumed: the contract's net signed quantity is added up backwards
    over the newest sessions until it equals Kite's ``overnight``; the position before that window was then flat (net
    quantity is additive whatever FIFO did inside). The window's fills (oldest first) must build an OPEN last leg on
    the carried side whose open quantity is the carried quantity (``build_legs``, the same FIFO as today's legs).
    Returns {"lots": the FIFO remainder oldest first [{"qty", "price", "row"}], "price": their average, "sessions",
    "first_entry_price", "entry_at", "entry_session", "realised_before"} or {"reason": plain words}. Pure."""
    if not overnight:
        return {"reason": "nothing was carried overnight"}
    total, window = 0, None
    for i, (session, fills) in enumerate(sessions):
        if any(f is None for f in fills):
            return {"reason": f"a stored fill of {session} is unusable"}
        total += sum(_signed(f) for f in fills if contract_key(f) == key)
        if total == overnight:
            window = sessions[:i + 1]
            break
    if window is None:   # ``more``: an older session may still complete the window
        return {"more": True, "reason": f"the server's stored fills of the last {len(sessions)} sessions do not add "
                                        "up to the quantity Kite carried"}
    tagged, where = [], {}
    for session, fills in reversed(window):
        for f in fills:
            if contract_key(f) == key:
                tagged.append(f)
                where[(str(f.get("trade_id")), f["at"])] = session
    legs = build_legs(tagged).get(key) or []
    leg = legs[-1] if legs else None
    side = "BUY" if overnight > 0 else "SELL"
    if leg is None or leg["status"] != "OPEN" or leg["side"] != side or leg["open_quantity"] != abs(overnight) \
            or leg["open_avg"] is None:
        return {"reason": "the server's stored fills do not leave the carried quantity open on its side"}
    closed, lots = int(leg["closed_qty"]), []
    for row in leg["fill_list"]:   # FIFO: the leg's oldest entry fills were closed first
        if row["effect"] != "OPEN":
            continue
        used = min(closed, int(row["qty"]))
        closed -= used
        if int(row["qty"]) > used:
            session = where.get((str(row.get("trade_id")), row["time"]))
            lots.append({"qty": int(row["qty"]) - used, "price": float(row["price"]),
                         "row": {**row, "qty": int(row["qty"]) - used, "session": session, "carried": True}})
    qty = sum(lot["qty"] for lot in lots)
    if qty != abs(overnight):
        return {"reason": "the server's stored fills do not leave the carried quantity open on its side"}
    first = leg["fill_list"][0]
    return {"lots": lots, "price": round(sum(lot["qty"] * lot["price"] for lot in lots) / qty, 4),
            "sessions": sorted({lot["row"]["session"] for lot in lots if lot["row"]["session"]}),
            "first_entry_price": leg["first_entry_price"], "entry_at": leg["entry_at"],
            "entry_session": where.get((str(first.get("trade_id")), first["time"])),
            "realised_before": leg["realised"]}


def lots_from_rows(rows: list[dict]) -> list[dict]:
    """T-2809: the carried entry lots a record kept in its ``fill_list`` (rows marked ``carried``), for a rebuild."""
    return [{"qty": int(r["qty"]), "price": float(r["price"]), "row": dict(r)} for r in rows if r.get("carried")]


# T-2804: a leg rebuilt from the fills a record kept from an earlier read of the same session (never from Kite's average)
STORED_FILLS_SOURCE = "STORED_FROM_EARLIER_FILLS_READ"


def leg_from_stored(pos: dict, held: int | None, day: str) -> dict | None:
    """T-2804 (live 5 Nov 03:49 IST: all four open legs lost their fills): the OPEN leg of a stored record rebuilt from
    the fills it kept (``fill_list``, plus the carried quantity of ``carry_day`` for a carried leg), for a read that has
    no fills leg of its own for the contract (the trade journal not captured yet after a restart, or the new calendar
    day's empty journal after midnight while Kite still lists the session's book). Only when those fills are of the
    read's session ``day`` (``session_realised``, set by the last fills read) and still add up to Kite's signed held
    quantity ``held`` on the record's side; otherwise None (the caller labels an estimate). Pure; same FIFO as above."""
    rows = pos.get("fill_list")
    known = pos.get("session_realised") or {}
    key = str(pos.get("position_key") or "")
    parts = key.split("|")
    if not isinstance(rows, list) or known.get("session") != day or not held or len(parts) != 3 \
            or pos.get("product_reconciliation"):
        return None
    exchange, symbol, product = parts
    sign = 1 if pos.get("side") == "BUY" else -1
    carries = None
    if pos.get("carried") or pos.get("carried_into") == day:
        cd = pos.get("carry_day") or {}
        qty = abs(int(_num(cd.get("quantity")) or 0))
        if cd.get("day") != day or not qty:
            return None
        carries = {key: {"quantity": sign * qty, "price": _num(cd.get("carry_price")), "basis": pos.get("carry_basis")}}
    elif not rows:
        return None
    try:
        lots = lots_from_rows(rows)
        if carries and lots:   # T-2809: the carried quantity's own entry fills, when the record kept them
            if sum(lot["qty"] for lot in lots) != sign * carries[key]["quantity"]:
                return None
            carries[key]["lots"] = lots
        fills = [{"trade_id": r.get("trade_id"), "order_id": r.get("order_id"), "symbol": symbol, "exchange": exchange,
                  "product": product, "side": r["side"], "quantity": int(r["qty"]), "price": float(r["price"]),
                  "at": str(r["time"]), **{n: r[n] for n in _ORDER_EVIDENCE if r.get(n)}}
                 for r in rows if not r.get("carried")]
    except (KeyError, TypeError, ValueError):
        return None
    legs = build_legs(fills, carries).get(key) or []
    if len(legs) != 1:
        return None
    leg = legs[0]
    if leg["status"] != "OPEN" or leg["side"] != pos.get("side") or sign * leg["open_quantity"] != held:
        return None
    leg.update(leg_no=pos.get("leg_no") or 1, session=day, fills_source=STORED_FILLS_SOURCE)
    if carries:
        cd = pos["carry_day"]
        leg.update(carry_quantity=abs(int(_num(cd.get("quantity")) or 0)), carry_price=_num(cd.get("carry_price")),
                   carry_prev_close=_num(cd.get("prev_close")))
    return leg


def open_leg_charges(kind: str | None, product: str | None, side: str | None, entry_value_today: float | None,
                     entry_orders: list[float] | None, exit_value: float | None, exit_orders: list[float] | None,
                     cfg: dict | None, exchange: str | None = None, tradingsymbol: str | None = None,
                     estimate_value: float | None = None) -> dict:
    """T-400 (review M1): actual charges already paid on an OPEN leg today, split into the entry orders and the
    partial-exit orders (contract-note rounding per part, no slippage). None where an input is unknown.
    ``estimate_value`` (owner 5 Nov 2026, live: every card "Risk not known" on legs whose fills were never stored, e.g.
    carried legs recorded before T-391.BE1): the leg's average entry x open quantity. When the entry fills are unknown
    the entry charges are ESTIMATED from it as one order with the same costs.yaml formula (``entry_basis`` ESTIMATE,
    ``reason`` says so), so the risk at the stop is known; without it they stay None."""
    out = {"entry": None, "partial_exit": None, "reason": None, "entry_basis": "FILLS"}
    if cfg is None:
        out["reason"] = "costs config unavailable"
        return out
    buy_side = side == "BUY"
    if entry_orders is None or entry_value_today is None:
        if estimate_value is None or estimate_value <= 0:
            out["reason"] = "entry fills unknown for this leg"
            return out
        ch = charges(kind, product, estimate_value if buy_side else 0.0, 0.0 if buy_side else estimate_value,
                     [estimate_value], cfg, orders_basis="ESTIMATE_AVG_ENTRY_X_QUANTITY", exchange=exchange,
                     tradingsymbol=tradingsymbol)
        out.update(entry=ch.get("total"), entry_basis="ESTIMATE",
                   reason=ch.get("reason") or "estimate: entry fills not stored, entry charges from the average entry x "
                                              "quantity as one order (config/costs.yaml rates)")
    elif not entry_orders:
        out["entry"] = 0.0      # carried from an earlier session and nothing added today: no entry charge today
    else:
        ch = charges(kind, product, entry_value_today if buy_side else 0.0, 0.0 if buy_side else entry_value_today,
                     entry_orders, cfg, exchange=exchange, tradingsymbol=tradingsymbol)
        out["entry"], out["reason"] = ch.get("total"), ch.get("reason")
    if not exit_orders:
        out["partial_exit"] = 0.0
    elif exit_value is not None:
        ch = charges(kind, product, 0.0 if buy_side else exit_value, exit_value if buy_side else 0.0, exit_orders, cfg,
                     exchange=exchange, tradingsymbol=tradingsymbol)
        out["partial_exit"] = ch.get("total")
        out["reason"] = out["reason"] or ch.get("reason")
    return out


# ── T-391.BE3: who placed the exit of a closed leg ─────────────────────────────────────────────────────────────
# Zerodha squares off open MIS positions itself (F&O at 15:26, equity 15:12 CAS / 15:25 others) and charges Rs 50 +
# 18 % GST per order it squares off; the RMS desk may also square off a position for margin, with the same charge.
# Sources, read 8 Oct 2026 (the dated values live in config/broker_rules.yaml, never here):
#   https://support.zerodha.com/category/trading-and-markets/trading-faqs/market-sessions/articles/intraday-auto-square-off-timings
#   https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/auto-square-off
# Neither page says how a square-off order is marked in the order book. The only documented field is the order's
# `placed_by`: "ID of the user that placed the order. This may differ from the user's ID for orders placed outside
# of Kite, for instance, by dealers at the brokerage" (https://kite.trade/docs/connect/v3/orders/, read 8 Oct 2026).
# So the exit source is derived ONLY from placed_by against the account's own user id, never from the exit time.
EXIT_YOUR_ORDER = "YOUR_ORDER"
EXIT_BROKER_MIS_SQUARE_OFF = "BROKER_MIS_SQUARE_OFF"
EXIT_BROKER_PLACED = "BROKER_PLACED"
EXIT_UNKNOWN = "UNKNOWN"
NO_ORDER_EVIDENCE = ("Kite fills (/trades) carry no placed_by, tag or status message and the Tracker stores no order "
                     "book, so who placed the exit order is not recorded; the exit time alone is not evidence")


def exit_source(fill_list: list[dict] | None, product: str | None) -> dict:
    """Exit source of a CLOSED leg from its exit fills' order evidence. Every exit fill must carry `placed_by` and
    the account's `user_id`; otherwise UNKNOWN with the reason. Any exit order placed by someone other than the
    account holder is a broker exit: BROKER_MIS_SQUARE_OFF on an MIS leg, BROKER_PLACED otherwise."""
    if fill_list is None:
        return {"source": EXIT_UNKNOWN, "reason": "the leg's fills are not stored (recorded before T-391.BE1 or "
                                                  "closed without fills)", "broker_orders": None}
    exits = [f for f in fill_list if f.get("effect") == "CLOSE"]
    if not exits:
        return {"source": EXIT_UNKNOWN, "reason": "no exit fill for this leg", "broker_orders": None}
    if any(not f.get("placed_by") or not f.get("user_id") for f in exits):
        return {"source": EXIT_UNKNOWN, "reason": NO_ORDER_EVIDENCE, "broker_orders": None}
    broker = sorted({str(f.get("order_id") or f"fill:{f.get('trade_id')}") for f in exits
                     if f["placed_by"] != f["user_id"]})
    if not broker:
        return {"source": EXIT_YOUR_ORDER, "reason": None, "broker_orders": [],
                "basis": "every exit order's placed_by is the account's user id (Kite order book)"}
    mis = str(product or "").upper() == "MIS"
    return {"source": EXIT_BROKER_MIS_SQUARE_OFF if mis else EXIT_BROKER_PLACED, "reason": None,
            "broker_orders": broker,
            "basis": f"{len(broker)} exit order(s) placed_by someone other than the account (Kite order book)"}


def square_off_charge(source: dict, charge_cfg: dict | None) -> dict | None:
    """Zerodha's square-off charge for a broker exit: rupees per order x broker exit orders, plus GST, from
    config/broker_rules.yaml (zerodha.auto_square_off_charge). None when the exit is not a broker exit; total None
    with a reason when the configured charge is unreadable."""
    orders = source.get("broker_orders")
    if source.get("source") not in (EXIT_BROKER_MIS_SQUARE_OFF, EXIT_BROKER_PLACED) or not orders:
        return None
    per, gst = _num((charge_cfg or {}).get("rupees_per_order")), _num((charge_cfg or {}).get("gst_pct"))
    if per is None or gst is None:
        return {"total": None, "orders": len(orders),
                "reason": "broker_rules.yaml zerodha.auto_square_off_charge not readable"}
    base = round(per * len(orders), 2)
    tax = round(base * gst / 100.0, 2)
    return {"total": round(base + tax, 2), "charge": base, "gst": tax, "orders": len(orders),
            "rupees_per_order": per, "gst_pct": gst, "basis": "config/broker_rules.yaml (Zerodha support, 8 Oct 2026)"}


# ── T-620 (G8, D-04): THE per-leg P&L contract ───────────────────────────────────────────────────────────────────
# The same closed leg showed "loss Rs 1,036.75 before charges (charges UNKNOWN)" on the desk and "Rs 1,181.42 after
# Rs 144.67 charges" on Personal trades: the Orchestrator's /monitor closed rows passed only the gross `realised`
# while the Tracker's closed-trades read added charges, so two surfaces built one figure two ways. Every per-leg
# gross / charges / net figure is built HERE, once, and every view (Tracker positions + closed trades + day block +
# risk inputs, Orchestrator monitor / personal closed / personal summary / day facts, the server Personal trades)
# reads these fields. Older field names (gross_pnl, net_pnl, costs, pnl_since_entry, risk_inputs.charges) are aliases
# of these values, never a second calculation. Field list and meaning: docs/ARCHITECTURE.md section 11, "Personal trades" (P&L contract T-620).
PNL_CONTRACT_VERSION = "TRACKER_PNL_CONTRACT_V1"
PNL_CONTRACT_FIELDS = ("gross_since_entry", "charges_since_entry", "net_since_entry", "pnl_today", "charges_today",
                       "net_today")
CHARGES_SOURCE = ("MIA_ESTIMATE_COSTS_YAML: config/costs.yaml rates (zerodha.com/charges) on the leg's executed order "
                  "values, plus Zerodha's square-off charge for a broker exit (config/broker_rules.yaml); not the "
                  "broker contract note")
GROSS_SINCE_ENTRY_BASIS = ("SINCE_ENTRY_FILLS_FIFO_V1: realised (FIFO from fills, incl. a carried leg's earlier-session "
                           "realised part) + open quantity x (LTP - open average); before charges")
NET_SINCE_ENTRY_BASIS = "net_since_entry = gross_since_entry - charges_since_entry (closed leg)"
NET_TODAY_BASIS = "net_today = pnl_today - charges_today (closed leg; a carried lot from the previous session close)"
OPEN_CHARGES_REASON = ("leg still open: its charges are final only when it closes (charges paid so far: "
                       "risk_inputs.entry_charges / partial_exit_charges)")
# Owner 5 Nov 2026 (live: every open card's P&L "—" on legs whose fills were never stored, e.g. carried legs recorded
# before T-391.BE1, although the price, average and quantity were known): such a leg's open P&L is ESTIMATED from the
# average entry (Kite's net average) at the row price. Kite's blended average can differ from the FIFO average after a
# re-entry (the 5 Oct fault), so the figure is labelled and the fills-basis fields (pnl / unrealised) stay unknown.
NO_FILLS_BASIS = "KITE_NET_AVERAGE_NO_FILLS"
GROSS_NO_FILLS_BASIS = ("ESTIMATE_AVERAGE_ENTRY_NO_FILLS: open quantity x (price - average entry (fills not stored)); "
                        "before charges")
NET_ESTIMATE_BASIS = ("ESTIMATE: gross since entry - entry charges - exit charges at the row price, one order per side "
                      "(config/costs.yaml rates); charges are final only when the leg closes")


def open_estimate(pos: dict, cfg: dict | None) -> dict | None:
    """An OPEN leg without stored fills (NO_FILLS_BASIS): gross since entry = side x (row price - average entry) x open
    quantity, and the net if it closed at that price = gross - the entry and exit charges as one order per side (the
    one ``charges`` formula, labelled ESTIMATE). None when the leg is not such a leg or its average, quantity, side or
    price is unknown (then the contract keeps its own reason)."""
    if pos.get("status") != "OPEN" or pos.get("pnl_basis") != NO_FILLS_BASIS:
        return None
    avg, ltp, qty = _num(pos.get("avg_price")), _num(pos.get("ltp")), abs(_num(pos.get("quantity")) or 0)
    side = pos.get("side")
    if avg is None or avg <= 0 or ltp is None or not qty or side not in ("BUY", "SELL"):
        return None
    gross = unrealised({"status": "OPEN", "side": side, "open_avg": avg, "open_quantity": qty}, ltp)
    entry_v, exit_v = round(avg * qty, 2), round(ltp * qty, 2)
    buy, sell = (entry_v, exit_v) if side == "BUY" else (exit_v, entry_v)
    ch = charges(pos.get("kind"), pos.get("product"), buy, sell, [entry_v, exit_v], cfg,
                 "ESTIMATE_AVG_ENTRY_AND_PRICE_ONE_ORDER_PER_SIDE", exchange=pos.get("exchange"),
                 tradingsymbol=pos.get("tradingsymbol"))
    total = ch.get("total")
    return {"gross": gross, "charges": total, "net": None if total is None else round(gross - total, 2),
            "reason": None if total is not None else f"estimated charges unknown: {ch.get('reason') or 'costs.yaml'}"}


OPEN_PNL_BASIS = "open quantity x (LTP - average), FIFO from fills; before charges; lots already sold are not in it"


def book_figures(realised: float | None, unreal: float | None, before: float | None, closed: bool) -> dict:
    """T-3177: one leg against Kite's book (pure). A leg's ``realised`` is the part booked in the session of its last
    fills read, ``before`` (carry_in.realised_before) what it booked in earlier sessions. Kite's positions book, as the
    owner's screens showed it on 6 Nov (total 1,43,578 with the sales) and 7 Nov 07:15 (total 29,073, open lots only),
    holds the sales since its last reset plus open quantity x (LTP - average); a reset drops the sales.
      open_pnl        open quantity x (LTP - average): equal to Kite's row whenever its book has no sales on the row
      booked_today    realised: the sales Kite's book still counts until it resets
      booked_earlier  before: money Kite's book no longer holds, kept here so that it is never lost
      book_gross      booked_today + open_pnl: Kite's row P&L in the session of the sales"""
    open_pnl = None if closed else unreal
    gross = None if realised is None or (not closed and unreal is None) else round(realised + (open_pnl or 0.0), 2)
    return {"open_pnl": open_pnl, "open_pnl_basis": None if closed else OPEN_PNL_BASIS,
            "booked_today": realised, "booked_earlier": before, "book_gross": gross}


def pnl_contract(pos: dict, cfg: dict | None, carried: bool, square_off_cfg: dict | None = None) -> dict:
    """The explicit per-leg P&L contract of one stored leg record (pure). Six figures, each with a basis label and,
    when unknown, None + `<field>_reason` (never 0):

      gross_since_entry    realised (+ carry_in.realised_before) + unrealised, FIFO fills from the leg's entry

    Beside them, the split Kite's book needs (T-3177, ``book_figures``): open_pnl, booked_today, booked_earlier, book_gross.

      charges_since_entry  closed leg: leg_charges (costs.yaml, every executed order of the leg) + square-off charge
      net_since_entry      gross_since_entry - charges_since_entry
      pnl_today            today_figures: a carried quantity marked from the previous session close (Kite day / M2M)
      charges_today        closed leg: today_leg_charges (a carried lot's earlier order excluded) + square-off charge
      net_today            pnl_today - charges_today

    `carried` = the leg was carried into the day being valued. Charges and nets of an OPEN leg are None with
    OPEN_CHARGES_REASON (exit charges are not paid yet)."""
    status = pos.get("status")
    closed = status == "CLOSED"
    realised = _num(pos.get("realised"))
    unreal = 0.0 if closed else _num(pos.get("unrealised"))
    carry_in = pos.get("carry_in") or None
    before = carry_in.get("realised_before", 0.0) if carry_in else 0.0
    gross_reason = ("no fills-based P&L for this leg (entry, exit or quantity unknown)" if realised is None
                    else "open P&L unknown (no last price)" if unreal is None
                    else "the realised part booked in an earlier session is unknown (carried leg)" if before is None
                    else None)
    gross = None if gross_reason else round(realised + (before or 0.0) + unreal, 2)
    tf = today_figures(pos.get("side"), status, realised, unreal, carried, pos.get("carry_day"))
    out = {"pnl_contract": PNL_CONTRACT_VERSION, "pnl_status": status,
           "gross_since_entry": gross, "gross_since_entry_basis": GROSS_SINCE_ENTRY_BASIS,
           "gross_since_entry_reason": gross_reason,
           "pnl_today": tf["pnl_today"], "pnl_today_basis": tf["pnl_today_basis"],
           "pnl_today_reason": tf["pnl_today_reason"],
           "net_since_entry_basis": NET_SINCE_ENTRY_BASIS, "net_today_basis": NET_TODAY_BASIS,
           "charges_source": CHARGES_SOURCE, **book_figures(realised, unreal, before, closed)}
    if not closed:
        est = open_estimate(pos, cfg) if gross is None else None
        if est is not None:
            out.update(gross_since_entry=est["gross"], gross_since_entry_basis=GROSS_NO_FILLS_BASIS,
                       gross_since_entry_reason=None)
            if out["open_pnl"] is None:   # no fills basis: the labelled estimate is the open figure too
                out.update(open_pnl=est["gross"], open_pnl_basis=GROSS_NO_FILLS_BASIS, book_gross=est["gross"])
        out.update(net_since_entry_estimate=None if est is None else est["net"],
                   charges_since_entry_estimate=None if est is None else est["charges"],
                   net_since_entry_estimate_basis=NET_ESTIMATE_BASIS if est is not None else None,
                   net_since_entry_estimate_reason=(est["reason"] if est is not None else
                                                    "estimated only for a leg whose fills are not stored"))
        out.update(charges_since_entry=None, charges_since_entry_reason=OPEN_CHARGES_REASON,
                   charges_since_entry_basis=None, charges_since_entry_parts=None,
                   charges_today=None, charges_today_reason=OPEN_CHARGES_REASON, charges_today_scope=None,
                   charges_today_parts=None, net_since_entry=None, net_since_entry_reason=OPEN_CHARGES_REASON,
                   net_today=None, net_today_reason=OPEN_CHARGES_REASON, square_off_charge=None)
        return out
    rms = square_off_charge(exit_source(pos.get("fill_list"), pos.get("product")), square_off_cfg)
    rms_total = None if rms is None else rms.get("total")
    rms_reason = None if rms is None or rms_total is not None else rms.get("reason")

    def with_rms(ch: dict) -> tuple[float | None, str | None]:
        if ch.get("total") is None:
            return None, ch.get("reason") or "charges unknown"
        if rms_reason:
            return None, rms_reason
        return round(ch["total"] + (rms_total or 0.0), 2), None

    entry_ch = leg_charges(pos, cfg)
    today_ch = today_leg_charges(pos, cfg, carried)
    ch_se, ch_se_reason = with_rms(entry_ch)
    ch_t, ch_t_reason = with_rms(today_ch)
    parts = lambda ch: None if ch.get("total") is None else {  # noqa: E731 - small local projection
        **{k: ch.get(k) for k in CHARGE_PARTS}, "square_off": rms_total or 0.0}
    net_se = None if gross is None or ch_se is None else round(gross - ch_se, 2)
    net_t = None if tf["pnl_today"] is None or ch_t is None else round(tf["pnl_today"] - ch_t, 2)
    out.update(charges_since_entry=ch_se, charges_since_entry_reason=ch_se_reason,
               charges_since_entry_basis=entry_ch.get("orders_basis"), charges_since_entry_parts=parts(entry_ch),
               charges_today=ch_t, charges_today_reason=ch_t_reason, charges_today_scope=today_ch.get("scope"),
               charges_today_scope_reason=today_ch.get("scope_reason"), charges_today_parts=parts(today_ch),
               net_since_entry=net_se,
               net_since_entry_reason=None if net_se is not None else (gross_reason or ch_se_reason),
               net_today=net_t,
               net_today_reason=None if net_t is not None else (tf["pnl_today_reason"] or ch_t_reason),
               square_off_charge=rms)
    return out

