"""T-3776 slice: the Same-bet label. Legs that lean the same way on the same underlying (or on underlyings correlated at or above
the config rho) are named "Same bet as your BANKNIFTY call"; opposite legs and uncorrelated ones are not; the Ideas entry card's
exposure says it too. A label only (D-006). Pure fixtures (SIMULATED); no network. Fails on the old code: no same-bet notion."""
from __future__ import annotations

import math

from ideas import exposure as ex
from shared.contracts import correlation as corr
from shared.contracts.same_bet import bet_name, direction, same_bets


def item(key, underlying, d, source="position", name=None):
    return {"key": key, "name": name or bet_name(underlying, "OPTION", "CE" if d == 1 else "PE"), "underlying": underlying,
            "direction": d, "source": source}


def test_same_underlying_same_direction_is_one_bet_and_opposite_is_not():
    items = [item("a", "BANKNIFTY", 1), item("b", "BANKNIFTY", 1, "alert"), item("c", "BANKNIFTY", -1)]
    out = same_bets(items)
    assert out["a"] == {"same_bet_as": ["b"], "label": "Same bet as the Bank NIFTY call alert"}
    assert out["b"] == {"same_bet_as": ["a"], "label": "Same bet as your Bank NIFTY call"}
    assert "c" not in out                                       # the put leans the other way: not the same bet


def test_correlated_underlyings_count_only_from_the_config_rho_and_never_without_a_reading():
    items = [item("n", "NIFTY", 1), item("b", "BANKNIFTY", 1)]
    assert same_bets(items) == {}                               # no correlation read: only the same underlying counts
    high = same_bets(items, lambda a, b: 0.91, 0.8)
    assert set(high) == {"n", "b"} and high["n"]["label"] == "Same bet as your Bank NIFTY call"
    assert same_bets(items, lambda a, b: 0.79, 0.8) == {}       # just under
    assert same_bets(items, lambda a, b: None, 0.8) == {}       # a unit with no stored bars: unknown is not "same"


def test_a_leg_whose_direction_is_unknown_and_many_partners_are_said_plainly():
    assert same_bets([item("x", "NIFTY", None), item("y", "NIFTY", None)]) == {}
    many = same_bets([item("p1", "TCS", 1, name="TCS call"), item("p2", "TCS", 1, name="TCS shares"),
                      item("p3", "TCS", 1, "alert", name="TCS call")])
    assert many["p3"]["label"] == "Same bet as your TCS call and 1 more"
    assert direction("OPTION", "PE", "SELL") == 1 and direction("FUTURE", None, "SELL") == -1 and direction("OPTION", None, "BUY") is None
    assert [bet_name("BANKNIFTY", "OPTION", "PE"), bet_name("TCS", "EQUITY", None), bet_name("NIFTY", "FUTURE", None)] == \
        ["Bank NIFTY put", "TCS shares", "NIFTY 50 future"]


def _series(n, seed=1.0, step=0.01):
    out, value = [], 100.0
    for i in range(n):
        value *= math.exp(step * math.sin(seed * (i + 1)))
        out.append(value)
    return out


def test_the_entry_cards_exposure_names_the_same_bet_from_the_config_rho():
    nifty = _series(61, 1.0)
    held = [{"name": "BANKNIFTY 25 NOV 60000 CE", "underlying": "BANKNIFTY", "kind": "OPTION", "option_type": "CE", "side": "BUY"},
            {"name": "NIFTY 25 NOV 25000 PE", "underlying": "NIFTY", "kind": "OPTION", "option_type": "PE", "side": "BUY"}]
    card = {"underlying": "BANKNIFTY", "kind": "OPTION", "option_type": "CE", "side": "BUY"}
    closes = {"BANKNIFTY": nifty, "NIFTY": list(nifty)}          # identical series: rho 1
    out = ex.evaluate(card, held, None, closes=closes, sessions=60, one_r=3000.0, card_loss_per_lot=1000.0, same_bet_min_rho=0.8)
    assert [r["same_bet"] for r in out["related"]] == [True, False]       # the held put is the other way
    assert out["same_bet"] == "Same bet as your Bank NIFTY call"
    # NIFTY call card with the Bank NIFTY call held: correlated and the same way
    card2 = {"underlying": "NIFTY", "kind": "OPTION", "option_type": "CE", "side": "BUY"}
    out2 = ex.evaluate(card2, held[:1], None, closes=closes, sessions=60, one_r=3000.0, card_loss_per_lot=1000.0, same_bet_min_rho=0.8)
    assert out2["related"][0]["rho"] == 1.0 and out2["same_bet"] == "Same bet as your Bank NIFTY call"
    # no threshold configured: only the same underlying is the same bet, and with nothing held there is no line
    out3 = ex.evaluate(card2, held[:1], None, closes=closes, sessions=60, one_r=3000.0, card_loss_per_lot=1000.0)
    assert out3["same_bet"] is None
    assert ex.evaluate(card, [], None, closes={}, sessions=60, one_r=1.0, card_loss_per_lot=1.0)["same_bet"] is None
    assert corr.rho(nifty, list(nifty), 60)[0] == 1.0
