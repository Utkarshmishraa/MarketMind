"""T-3776 slice: two open legs that are one bet (the same underlying, leaning the same way) say so in the co-pilot block of
their Trades rows; an opposite leg does not. SIMULATED tracker of test_trades_view, fixed clock. Fails on the old code: no label."""
from __future__ import annotations

from trades.tests.test_trades_view import OPEN, make


def leg(id_, name, option_type, side="BUY", underlying="NIFTY"):
    return {**OPEN, "id": id_, "name": name, "tradingsymbol": f"{underlying}26N1124500{option_type}", "kind": "OPTION",
            "underlying": underlying, "option_type": option_type, "side": side}


def rows_of(items):
    tracker, view = make()
    tracker.body["items"] = [*items, *[i for i in tracker.body["items"] if i["id"] != "o1"]]
    view.build()
    return {r["id"]: r for r in view.body()["parts"]["open"]["rows"]}


def test_two_calls_on_one_underlying_are_the_same_bet_and_a_put_is_not():
    rows = rows_of([leg("a", "NIFTY 24500 CE", "CE"), leg("b", "NIFTY 24700 CE", "CE"), leg("c", "NIFTY 24000 PE", "PE")])
    assert rows["a"]["copilot"]["same_bet"] == "Same bet as your NIFTY 50 call"
    assert rows["b"]["copilot"]["same_bet"] == "Same bet as your NIFTY 50 call"
    assert "same_bet" not in rows["c"]["copilot"]                       # the put leans the other way


def test_a_short_put_leans_like_a_long_call_and_a_lone_leg_has_no_label():
    rows = rows_of([leg("a", "NIFTY 24500 CE", "CE"), leg("s", "NIFTY 24000 PE", "PE", side="SELL"),
                    leg("t", "BANKNIFTY 52000 CE", "CE", underlying="BANKNIFTY")])
    assert rows["a"]["copilot"]["same_bet"] == "Same bet as your NIFTY 50 put"      # the sold put gains when NIFTY rises too
    assert rows["s"]["copilot"]["same_bet"] == "Same bet as your NIFTY 50 call"
    assert "same_bet" not in rows["t"]["copilot"]                       # another underlying, no correlation read here
