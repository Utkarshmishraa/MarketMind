"""T-253 (F2): per-leg P&L, open average and day numbers from fills (FIFO). SYNTHETIC fixtures with the 5 Oct shapes:
re-entries, partial exits, averaging, carry-over and sign errors."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from trade_tracker import fills_basis as fb

T0 = datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc)


def f(side, qty, price, minute, tid, symbol="X"):
    return {"trade_id": tid, "symbol": symbol, "exchange": "NFO", "product": "NRML", "side": side, "quantity": qty,
            "price": price, "at": (T0 + timedelta(minutes=minute)).isoformat()}


def legs_of(fills, carries=None, key="NFO|X|NRML"):
    return fb.build_legs(fills, carries)[key]


def test_five_reentries_are_five_legs_with_their_own_prices():
    fills = []
    for n in range(5):
        fills += [f("BUY", 100, 50 + n, n * 10, f"b{n}"), f("SELL", 100, 52 + n * 2, n * 10 + 5, f"s{n}")]
    legs = legs_of(fills)
    assert [leg["leg_no"] for leg in legs] == [1, 2, 3, 4, 5] and all(l["status"] == "CLOSED" for l in legs)
    assert [leg["realised"] for leg in legs] == [200.0, 300.0, 400.0, 500.0, 600.0]
    assert [leg["entry_avg"] for leg in legs] == [50, 51, 52, 53, 54]


def test_day_average_price_would_give_the_wrong_sign_fills_do_not():
    """Leg 1 loses (buy 100, sell 90); leg 2 wins (buy 80, sell 120). A blended day average (buy 90 / sell 105)
    would show leg 1 as a gain; the fills show -1,000 and +4,000."""
    legs = legs_of([f("BUY", 100, 100, 0, "a"), f("SELL", 100, 90, 5, "b"), f("BUY", 100, 80, 10, "c"),
                    f("SELL", 100, 120, 15, "d")])
    assert [leg["realised"] for leg in legs] == [-1000.0, 4000.0]


def test_partial_exit_is_fifo_and_leaves_the_right_open_average():
    legs = legs_of([f("BUY", 100, 50, 0, "a"), f("BUY", 100, 60, 1, "b"), f("SELL", 100, 70, 2, "c")])
    assert len(legs) == 1 and legs[0]["status"] == "OPEN"
    assert legs[0]["realised"] == 2000.0           # against the oldest lot (50), not the 55 blended average
    assert legs[0]["open_quantity"] == 100 and legs[0]["open_avg"] == 60.0 and legs[0]["first_entry_price"] == 50.0
    assert legs[0]["max_quantity"] == 200
    pnl = fb.leg_pnl(legs[0], 65.0)
    assert pnl == {"realised": 2000.0, "unrealised": 500.0, "total": 2500.0, "basis": fb.BASIS}


def test_averaging_up_changes_the_average_not_the_anchor():
    legs = legs_of([f("BUY", 100, 50, 0, "a"), f("BUY", 300, 70, 1, "b")])
    assert legs[0]["open_avg"] == 65.0 and legs[0]["first_entry_price"] == 50.0 and legs[0]["status"] == "OPEN"


def test_a_flip_closes_one_leg_and_opens_the_next():
    legs = legs_of([f("BUY", 100, 50, 0, "a"), f("SELL", 150, 60, 1, "b")])
    assert [(l["side"], l["status"]) for l in legs] == [("BUY", "CLOSED"), ("SELL", "OPEN")]
    assert legs[0]["realised"] == 1000.0 and legs[1]["open_quantity"] == 50 and legs[1]["first_entry_price"] == 60


def test_carried_position_with_and_without_a_known_price():
    carry = {"NFO|X|NRML": {"quantity": 100, "price": 100.0, "basis": "KITE_NET_AVERAGE_NO_DAY_FILLS"}}
    legs = legs_of([f("SELL", 100, 90, 5, "s")], carry)
    assert legs[0]["carried"] and legs[0]["realised"] == -1000.0 and legs[0]["entry_at"] is None
    unknown = {"NFO|X|NRML": {"quantity": 100, "price": None, "basis": "CARRY_PRICE_UNKNOWN"}}
    legs = legs_of([f("SELL", 100, 90, 5, "s")], unknown)
    assert legs[0]["realised"] is None and legs[0]["entry_avg"] is None      # unknown stays unknown


def test_carry_price_solved_from_kite_figures():
    assert fb.carry_price(100, 100.0, []) == (100.0, "KITE_NET_AVERAGE_NO_DAY_FILLS")
    # net average 105 over carry 100 + day buy 100 @ 110  ->  carry price 100
    day = [{"side": "BUY", "quantity": 100, "price": 110.0}]
    assert fb.carry_price(100, 105.0, day) == (100.0, "DERIVED_FROM_KITE_NET_AVERAGE")
    # flat: Kite pnl -1,000 after selling 100 @ 90 -> carry price 100, labelled with its basis
    assert fb.carry_price(100, None, [{"side": "SELL", "quantity": 100, "price": 90.0}], -1000.0) == \
        (100.0, "DERIVED_FROM_KITE_PNL")
    assert fb.carry_price(100, None, []) == (None, "CARRY_PRICE_UNKNOWN")


def test_carry_price_matches_the_live_8_oct_kite_rows():
    """Live 8 Oct 2026 (Kite net rows, flat): NIFTY 22550 CE carried long 65, sold 65 @ 131.35, pnl -1979.25 ->
    161.8 (the 7 Oct buy fill); TATASTEEL 175 PE carried long 5500, sold 5500 @ 4.4, pnl +605 -> 4.29 (the 7 Oct
    buy fills). Kite's realised was 0.0 on both rows, which gave the exit price and a false 0."""
    assert fb.carry_price(65, 0.0, [{"side": "SELL", "quantity": 65, "price": 131.35}], -1979.25) == \
        (161.8, "DERIVED_FROM_KITE_PNL")
    assert fb.carry_price(5500, 0.0, [{"side": "SELL", "quantity": 5500, "price": 4.4}], 605.0)[0] == 4.29


def test_day_summary_counts_completed_legs_and_keeps_unknown_unknown():
    items = [{"status": "CLOSED", "realised": 500.0, "unrealised": 0.0, "carried": False, "costs": 20.0},
             {"status": "CLOSED", "realised": -200.0, "unrealised": 0.0, "carried": True, "costs": 20.0},
             {"status": "OPEN", "realised": 100.0, "unrealised": 50.0, "carried": False}]
    d = fb.day_summary(items, "2026-10-05", 2)
    assert d["trades"] == 2 and d["open_legs"] == 1 and d["entries_today"] == 2 and d["wins"] == 1 and d["losses"] == 1
    assert d["realised"] == 400.0 and d["unrealised"] == 50.0 and d["total"] == 450.0 and d["costs"] == 40.0
    assert d["entries_label"] == "2 entries today (limit 2)"
    unknown = fb.day_summary(items + [{"status": "CLOSED", "realised": None, "carried": False}], "2026-10-05")
    assert unknown["realised"] is None and unknown["total"] is None and unknown["trades"] == 3
