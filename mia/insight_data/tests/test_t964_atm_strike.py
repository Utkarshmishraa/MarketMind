"""T-964 (audit T-912 row 11): one ATM strike rule, ties to the higher strike.

Before: insight_data.strikes.atm_strike used Python round() (half-to-even: 24575 -> 24600 but 24525 -> 24500),
history_api._atm and market_context.atm_buildup took the first nearest strike in list order (24575 -> 24550).
"""
from __future__ import annotations

import pytest

from insight_data import history_api
from market_contracts import strikes
from orchestrator import market_context as mc


@pytest.mark.parametrize("spot, step, expected", [
    (24575, 50, 24600.0),      # the audit case: old half-even also gave 24600
    (24525, 50, 24550.0),      # old half-even gave 24500 (490.5 -> 490): ties went down on even units
    (24574.99, 50, 24550.0),
    (24575.01, 50, 24600.0),
    (51250, 100, 51300.0),     # BANKNIFTY-style step, old half-even: 512.5 -> 512 -> 51200
    (24600, 50, 24600.0),
    (1012.5, 5, 1015.0),       # stock-option step, old: 202.5 -> 202 -> 1010
    (102.5, 2.5, 102.5),
    (101.25, 2.5, 102.5),      # 40.5 units -> 41 (old half-even: 40 -> 100.0)
])
def test_atm_strike_rounds_half_up(spot, step, expected):
    assert strikes.atm_strike(spot, step) == expected


def test_tie_rule_is_documented():
    assert "HALF_UP" in strikes.ATM_TIE_RULE and "higher strike" in strikes.ATM_TIE_RULE


def test_atm_from_strikes_uses_the_same_tie_rule():
    atm_from_strikes, atm_strike = strikes.atm_from_strikes, strikes.atm_strike
    assert atm_from_strikes(24575, [24550, 24600]) == 24600.0
    assert atm_from_strikes(24575, [24600, 24550]) == 24600.0     # order does not matter
    assert atm_from_strikes(24560, [24550, 24600]) == 24550.0
    assert atm_from_strikes(24575, []) is None
    assert atm_from_strikes(None, [24550]) is None
    # On a full grid the two owners agree everywhere, ties included.
    grid = [24000 + 50 * i for i in range(40)]
    for spot in range(24100, 25800, 5):
        assert atm_from_strikes(spot, grid) == atm_strike(spot, 50), spot


def test_history_fallback_atm_ties_to_higher_strike():
    rows = {24550.0: {}, 24600.0: {}}            # dict order puts the lower strike first
    assert history_api._atm({"atm": None, "spot": 24575}, rows) == 24600.0
    assert history_api._atm({"atm": 24550.0, "spot": 24575}, rows) == 24550.0   # a recorded ATM is kept
    assert history_api._atm({"atm": None, "spot": 24575}, {}) is None


def _leg(change, oi):
    return {"change": change, "changeinOpenInterest": oi}


def test_market_context_buildup_window_centres_on_the_same_tie_rule():
    chain = {"strikes": [{"strikePrice": float(k), "CE": _leg(1, 10), "PE": _leg(-1, 10)}
                         for k in range(24400, 24801, 50)]}
    cfg = {"buildup": {"atm_strikes_each_side": 1}}
    # An off-grid ATM exactly between 24550 and 24600 centres on 24600 (old code: 24550, first in list order).
    assert mc.atm_buildup(chain, 24575.0, cfg)["strikes"] == [24550.0, 24600.0, 24650.0]
    assert mc.atm_buildup(chain, 24550.0, cfg)["strikes"] == [24500.0, 24550.0, 24600.0]
