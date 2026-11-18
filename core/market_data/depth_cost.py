"""T-3741: the cost of walking a quoted order book for a quantity (execution cost measured per alert).

Kite's full quote gives five price levels a side (``depth`` {"buy": [{"price", "quantity", "orders"}, ...], "sell": [...]},
the shape market-data serves and the quote tape records; Kite docs https://kite.trade/docs/connect/v3/market-quotes/):
"buy" are the bids, "sell" the asks; a level without a positive price and quantity is left out. Buying a quantity takes the asks from the best one up, selling takes the bids
from the best one down. This module returns the average price of that walk and its cost against the middle of the best
bid and ask and against the touch (the best price on the side taken), in rupees and in ticks, with how many levels were
used. Five levels are all Kite gives: when they do not hold the quantity the walk says ``depth_exhausted`` and its cost is
the cost of the part they hold (a lower bound, never a guess at the levels beyond).

Pure arithmetic: no I/O, no clock, no order of any kind. A book is read as given; nothing here fetches one.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Mapping

BUY, SELL = "BUY", "SELL"
OK, EXHAUSTED, NO_BOOK = "OK", "DEPTH_EXHAUSTED", "NO_BOOK"


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def levels(raw: Iterable | None) -> list[tuple[float, float, int | None]]:
    """The usable levels of one side, as (price, quantity, orders): Kite's dicts or the quote tape's compact
    [price, quantity, orders] lists. A level without a positive price and quantity (Kite's empty level) is left out."""
    out: list[tuple[float, float, int | None]] = []
    for level in raw if isinstance(raw, (list, tuple)) else []:
        if isinstance(level, Mapping):
            price, qty, orders = _num(level.get("price")), _num(level.get("quantity")), _num(level.get("orders"))
        elif isinstance(level, (list, tuple)) and len(level) >= 2:
            price, qty = _num(level[0]), _num(level[1])
            orders = _num(level[2]) if len(level) >= 3 else None
        else:
            continue
        if price is not None and qty is not None and price > 0 and qty > 0:
            out.append((price, qty, int(orders) if orders is not None else None))
    return out


def book_sides(book: Mapping | None) -> tuple[list, list]:
    """(bids best first, asks best first) of a book shaped like Kite's ``depth``."""
    book = book if isinstance(book, Mapping) else {}
    bids = sorted(levels(book.get("buy")), key=lambda lv: -lv[0])
    asks = sorted(levels(book.get("sell")), key=lambda lv: lv[0])
    return bids, asks


def _r(value: float | None, places: int = 6) -> float | None:
    return None if value is None else round(value, places)


def walk(book: Mapping | None, side: str, quantity: float, tick: float | None = None) -> dict:
    """Walk ``book`` (Kite ``depth``) to ``side`` (BUY takes the asks, SELL takes the bids) ``quantity`` units.

    Returns the average fill price, the worst level touched, the quantity filled and left, ``levels_used`` and
    ``depth_exhausted``, the best bid / ask, the middle and spread, and the cost of the walk against the middle and against
    the touch: per unit and in total rupees (for the filled quantity) and, when ``tick`` is given, per unit in ticks.
    A cost is what the trade gives up (positive = worse than the reference) on either side. ``status`` is OK, DEPTH_EXHAUSTED
    (the five levels hold less than the quantity: the costs cover the filled part only) or NO_BOOK (nothing on the side
    taken). Raises ValueError for an unknown side, a quantity that is not a positive number or a tick that is not."""
    side = str(side or "").upper()
    if side not in (BUY, SELL):
        raise ValueError(f"side must be BUY or SELL, not {side!r}")
    want = _num(quantity)
    if want is None or want <= 0:
        raise ValueError(f"quantity must be a positive number, not {quantity!r}")
    tick_size = None if tick is None else _num(tick)
    if tick is not None and (tick_size is None or tick_size <= 0):
        raise ValueError(f"tick must be a positive number, not {tick!r}")
    bids, asks = book_sides(book)
    best_bid = bids[0][0] if bids else None
    best_ask = asks[0][0] if asks else None
    mid = (best_bid + best_ask) / 2 if best_bid is not None and best_ask is not None else None
    spread = best_ask - best_bid if mid is not None else None
    taken = asks if side == BUY else bids
    filled = notional = 0.0
    used = 0
    worst = None
    for price, qty, _orders in taken:
        if filled >= want:
            break
        take = min(qty, want - filled)
        filled += take
        notional += take * price
        used += 1
        worst = price
    out = {"side": side, "quantity": want, "filled_qty": filled, "unfilled_qty": want - filled,
           "levels_used": used, "levels_available": len(taken), "depth_exhausted": filled < want,
           "best_bid": best_bid, "best_ask": best_ask, "mid": _r(mid), "spread": _r(spread),
           "spread_ticks": _r(spread / tick_size, 4) if spread is not None and tick_size else None,
           "tick": tick_size, "avg_price": None, "worst_price": worst,
           "cost_vs_mid_per_unit": None, "cost_vs_mid_rs": None, "cost_vs_mid_ticks": None,
           "cost_vs_touch_per_unit": None, "cost_vs_touch_rs": None, "cost_vs_touch_ticks": None}
    if filled <= 0:
        return {**out, "status": NO_BOOK}
    avg = notional / filled
    sign = 1.0 if side == BUY else -1.0   # buying above a reference costs; selling below one costs
    touch = taken[0][0]
    per_touch = sign * (avg - touch)
    per_mid = sign * (avg - mid) if mid is not None else None
    out.update(avg_price=_r(avg), cost_vs_touch_per_unit=_r(per_touch), cost_vs_touch_rs=_r(per_touch * filled, 4),
               cost_vs_touch_ticks=_r(per_touch / tick_size, 4) if tick_size else None,
               cost_vs_mid_per_unit=_r(per_mid), cost_vs_mid_rs=_r(per_mid * filled, 4) if per_mid is not None else None,
               cost_vs_mid_ticks=_r(per_mid / tick_size, 4) if per_mid is not None and tick_size else None)
    return {**out, "status": EXHAUSTED if out["depth_exhausted"] else OK}


__all__ = ["walk", "levels", "book_sides", "BUY", "SELL", "OK", "EXHAUSTED", "NO_BOOK"]
