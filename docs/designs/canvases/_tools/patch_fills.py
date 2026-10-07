from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\trade_tracker\fills_basis.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:100])
    t = t.replace(old, new)


rep('''            "carry_basis": None, "_lots": deque(), "_unknown": False, "_orders": {}}''',
    '''            "carry_basis": None, "_lots": deque(), "_unknown": False, "_orders": {}, "_orders_open": {},
            "_orders_close": {}}''')
rep('''            leg["_orders"]["carry"] = None if price is None else price * abs(qty)
''', '''            leg["_orders"]["carry"] = None if price is None else price * abs(qty)
            leg["_orders_open"]["carry"] = leg["_orders"]["carry"]
''')
rep('''                    leg["_orders"][okey] = (leg["_orders"].get(okey) or 0.0) + remaining * price
                    leg["opened_qty"] += remaining''', '''                    leg["_orders"][okey] = (leg["_orders"].get(okey) or 0.0) + remaining * price
                    leg["_orders_open"][okey] = (leg["_orders_open"].get(okey) or 0.0) + remaining * price
                    leg["opened_qty"] += remaining''')
rep('''                    leg["_orders"][okey] = (leg["_orders"].get(okey) or 0.0) + matched * price
''', '''                    leg["_orders"][okey] = (leg["_orders"].get(okey) or 0.0) + matched * price
                    leg["_orders_close"][okey] = (leg["_orders_close"].get(okey) or 0.0) + matched * price
''')
rep('''    orders = leg.pop("_orders")
    # value of each executed order in this leg (brokerage is per order; a capped-% tariff needs each order's value)
    leg["order_values"] = None if any(v is None for v in orders.values()) else [round(v, 2) for v in orders.values()]
''', '''    orders = leg.pop("_orders")
    opens, closes = leg.pop("_orders_open"), leg.pop("_orders_close")
    # value of each executed order in this leg (brokerage is per order; a capped-% tariff needs each order's value)
    leg["order_values"] = None if any(v is None for v in orders.values()) else [round(v, 2) for v in orders.values()]
    # T-400 (review M1): the same split by side of the leg, for the daily budget of an OPEN leg (entry charges paid,
    # partial-exit charges). The carried quantity's order was placed in an earlier session: it is not a charge of today.
    today_opens = {k: v for k, v in opens.items() if k != "carry"}
    leg["entry_order_values"] = (None if any(v is None for v in today_opens.values())
                                 else [round(v, 2) for v in today_opens.values()])
    leg["entry_value_today"] = round(sum(today_opens.values()), 4) if leg["entry_order_values"] is not None else None
    leg["exit_order_values"] = [round(v, 2) for v in closes.values()]
    leg["exit_value"] = round(close_value, 4)
''')
t = t.rstrip("\n") + '''


def open_leg_charges(kind: str | None, product: str | None, side: str | None, entry_value_today: float | None,
                     entry_orders: list[float] | None, exit_value: float | None, exit_orders: list[float] | None,
                     cfg: dict | None) -> dict:
    """T-400 (review M1): actual charges already paid on an OPEN leg today, split into the entry orders and the
    partial-exit orders (contract-note rounding per part, no slippage). None where an input is unknown."""
    out = {"entry": None, "partial_exit": None, "reason": None}
    if cfg is None:
        out["reason"] = "costs config unavailable"
        return out
    if entry_orders is None or entry_value_today is None:
        out["reason"] = "entry fills unknown for this leg"
        return out
    buy_side = side == "BUY"
    if not entry_orders:
        out["entry"] = 0.0      # carried from an earlier session and nothing added today: no entry charge today
    else:
        ch = charges(kind, product, entry_value_today if buy_side else 0.0, 0.0 if buy_side else entry_value_today,
                     entry_orders, cfg)
        out["entry"], out["reason"] = ch.get("total"), ch.get("reason")
    if not exit_orders:
        out["partial_exit"] = 0.0
    elif exit_value is not None:
        ch = charges(kind, product, 0.0 if buy_side else exit_value, exit_value if buy_side else 0.0, exit_orders, cfg)
        out["partial_exit"] = ch.get("total")
        out["reason"] = out["reason"] or ch.get("reason")
    return out
'''
p.write_text(t, encoding="utf-8")
print("ok")
