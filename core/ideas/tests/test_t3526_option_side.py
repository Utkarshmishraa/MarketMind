"""T-3526: long vs short from fills (shared/contracts/option_side.py), never from CE / PE."""
from __future__ import annotations

from shared.contracts import option_side as os_
from trades import fills_basis


def fill(at, side, qty, symbol="RELIANCE26NOV1500PE", trade_id=None):
    return {"at": at, "side": side, "quantity": qty, "price": 10.0, "symbol": symbol, "exchange": "NFO",
            "product": "NRML", "trade_id": trade_id or at}


def test_a_sold_put_is_a_short_option_and_a_bought_call_a_long_one():
    sold_put = os_.classify_fills([fill("09:20", "SELL", 500)])
    assert sold_put["position"] == "SHORT" and sold_put["actions"][0]["action"] == os_.SELL_TO_OPEN
    bought_call = os_.classify_fills([fill("09:20", "BUY", 500, symbol="RELIANCE26NOV1500CE")])
    assert bought_call["position"] == "LONG" and bought_call["actions"][0]["action"] == os_.BUY_TO_OPEN


def test_opens_closes_and_a_flip():
    walk = os_.classify_fills([fill("09:20", "BUY", 500), fill("10:00", "SELL", 250), fill("11:00", "SELL", 750)])
    assert [(a["action"], a["quantity"]) for a in walk["actions"]] == [
        (os_.BUY_TO_OPEN, 500), (os_.SELL_TO_CLOSE, 250), (os_.SELL_TO_CLOSE, 250), (os_.SELL_TO_OPEN, 500)]
    assert walk["position"] == "SHORT" and walk["net_quantity"] == -500 and walk["opened_as"] == ["LONG", "SHORT"]


def test_a_carried_short_is_closed_by_a_buy():
    walk = os_.classify_fills([fill("09:20", "BUY", 500)], opening_quantity=-500)
    assert walk["actions"][0]["action"] == os_.BUY_TO_CLOSE and walk["position"] == "FLAT"
    assert walk["opened_as"] == ["SHORT"]


def test_an_unreadable_fill_makes_the_answer_unknown():
    walk = os_.classify_fills([fill("09:20", "BUY", 500), {"at": "09:30", "side": "?", "quantity": 5}])
    assert walk["position"] is None and walk["net_quantity"] is None and len(walk["unknown"]) == 1
    assert os_.classify_fills([fill("09:20", "BUY", 2.5)])["position"] is None


def test_leg_role_reads_the_trades_leg_side():
    legs = fills_basis.build_legs([fill("2026-11-13T09:20:00+05:30", "SELL", 500),
                                   fill("2026-11-13T10:20:00+05:30", "BUY", 500)])
    (leg,) = legs["NFO|RELIANCE26NOV1500PE|NRML"]
    role = os_.leg_role(leg, "OPTION")
    assert role == {"role": "SHORT", "opened_by": os_.SELL_TO_OPEN, "label": "option writer (short)"}
    assert os_.leg_role({"side": "BUY"}, "FUTURE")["label"] == "long"
    assert os_.leg_role({"side": None}) is None
