"""T-3741: the cost of walking a five-level book for a quantity (market_data.depth_cost). Hand-made SIMULATED books, no
I/O. Old code: there was no market_data.depth_cost (every test fails with ModuleNotFoundError)."""
from __future__ import annotations

import pytest

from market_data import depth_cost


def lv(price, qty, orders=1):
    return {"price": price, "quantity": qty, "orders": orders}


# A NIFTY-option-like book: tick 0.05, bid 100.00 / ask 100.10 (spread 2 ticks), five levels a side, Kite's shape.
BOOK = {"buy": [lv(100.00, 75), lv(99.95, 150), lv(99.90, 300), lv(99.85, 75), lv(99.80, 75)],
        "sell": [lv(100.10, 75), lv(100.15, 150), lv(100.20, 300), lv(100.25, 75), lv(100.30, 75)]}


def test_a_quantity_the_best_ask_holds_costs_half_the_spread_vs_mid_and_nothing_vs_touch():
    w = depth_cost.walk(BOOK, "BUY", 75, tick=0.05)
    assert w["status"] == "OK" and w["levels_used"] == 1 and not w["depth_exhausted"]
    assert w["avg_price"] == pytest.approx(100.10) and w["mid"] == pytest.approx(100.05)
    assert w["spread"] == pytest.approx(0.10) and w["spread_ticks"] == pytest.approx(2.0)
    assert w["cost_vs_mid_per_unit"] == pytest.approx(0.05) and w["cost_vs_mid_ticks"] == pytest.approx(1.0)
    assert w["cost_vs_mid_rs"] == pytest.approx(3.75)   # 0.05 x 75 units
    assert w["cost_vs_touch_per_unit"] == pytest.approx(0.0) and w["cost_vs_touch_rs"] == pytest.approx(0.0)


def test_a_buy_walks_the_asks_up_through_levels_and_averages_them():
    w = depth_cost.walk(BOOK, "BUY", 300, tick=0.05)   # 75 @ 100.10, 150 @ 100.15, 75 @ 100.20
    assert w["levels_used"] == 3 and w["worst_price"] == pytest.approx(100.20) and w["filled_qty"] == 300
    avg = (75 * 100.10 + 150 * 100.15 + 75 * 100.20) / 300
    assert w["avg_price"] == pytest.approx(avg)
    assert w["cost_vs_touch_per_unit"] == pytest.approx(avg - 100.10, abs=1e-6)
    assert w["cost_vs_touch_ticks"] == pytest.approx((avg - 100.10) / 0.05, abs=1e-3)
    assert w["cost_vs_mid_rs"] == pytest.approx((avg - 100.05) * 300)


def test_a_sell_walks_the_bids_down_and_its_cost_is_positive_below_the_reference():
    w = depth_cost.walk(BOOK, "SELL", 225, tick=0.05)   # 75 @ 100.00, 150 @ 99.95
    avg = (75 * 100.00 + 150 * 99.95) / 225
    assert w["status"] == "OK" and w["levels_used"] == 2 and w["avg_price"] == pytest.approx(avg)
    assert w["cost_vs_touch_per_unit"] > 0 and w["cost_vs_touch_per_unit"] == pytest.approx(100.00 - avg, abs=1e-6)
    assert w["cost_vs_mid_per_unit"] > 0 and w["cost_vs_mid_per_unit"] == pytest.approx(100.05 - avg, abs=1e-6)
    assert w["cost_vs_mid_ticks"] == pytest.approx((100.05 - avg) / 0.05, abs=1e-3)


def test_five_levels_that_do_not_hold_the_quantity_say_depth_exhausted_and_cost_only_the_filled_part():
    w = depth_cost.walk(BOOK, "BUY", 1000, tick=0.05)   # the asks hold 675
    assert w["status"] == "DEPTH_EXHAUSTED" and w["depth_exhausted"] is True
    assert w["levels_used"] == 5 == w["levels_available"]
    assert w["filled_qty"] == 675 and w["unfilled_qty"] == 325 and w["worst_price"] == pytest.approx(100.30)
    avg = (75 * 100.10 + 150 * 100.15 + 300 * 100.20 + 75 * 100.25 + 75 * 100.30) / 675
    assert w["avg_price"] == pytest.approx(avg) and w["cost_vs_mid_rs"] == pytest.approx((avg - 100.05) * 675)


def test_kites_empty_levels_and_an_unsorted_or_compact_book_are_read_as_the_real_levels():
    book = {"buy": [[99.95, 50, 2], [100.00, 25, 1], [0, 0, 0]],
            "sell": [lv(0, 0, 0), lv(100.20, 40), lv(100.10, 10), lv(0, 0, 0)]}
    w = depth_cost.walk(book, "BUY", 30)
    assert w["best_ask"] == 100.10 and w["best_bid"] == 100.00 and w["levels_available"] == 2
    assert w["avg_price"] == pytest.approx((10 * 100.10 + 20 * 100.20) / 30)
    assert w["cost_vs_mid_ticks"] is None and w["spread_ticks"] is None   # no tick given: no ticks, never a guess


def test_an_empty_side_is_no_book_and_a_one_sided_book_has_no_mid_cost():
    assert depth_cost.walk({"buy": BOOK["buy"], "sell": []}, "BUY", 75)["status"] == "NO_BOOK"
    assert depth_cost.walk(None, "SELL", 1)["status"] == "NO_BOOK"
    w = depth_cost.walk({"buy": [], "sell": BOOK["sell"]}, "BUY", 75, tick=0.05)
    assert w["status"] == "OK" and w["mid"] is None and w["cost_vs_mid_rs"] is None
    assert w["cost_vs_touch_rs"] == pytest.approx(0.0)


@pytest.mark.parametrize("side, qty, tick", [("HOLD", 1, None), ("BUY", 0, None), ("BUY", -5, None),
                                             ("BUY", float("nan"), None), ("SELL", 1, 0), ("SELL", 1, -0.05)])
def test_bad_inputs_are_refused_never_guessed(side, qty, tick):
    with pytest.raises(ValueError):
        depth_cost.walk(BOOK, side, qty, tick=tick)
