"""R-083 / T-253: THE verdict (server side): HOLD / BOOK / EXIT from the technical stop, trail and targets only.

Replaces the old parity test with the client positionAdvice (deleted with the TIGHTEN rule and the per-trade limit
stop). Advice on the user's own position; no orders. Sizing is separate information (sizing_for)."""
from __future__ import annotations

from trades.personal_rules import _indian, sizing_for, verdict_for

# SYNTHETIC position: NIFTY-style option, 65 units (one lot) at 152.75; rule stop 106, targets 188/220/260.
BASE = {"avg_price": 152.75, "anchor_entry": 152.75, "quantity": 65, "lots": 1, "lot_size": 65, "ltp": 161.5,
        "levels": {"stop": 106, "targets": [188, 220, 260]}}


def at(ltp, levels=None, **extra):
    return {**BASE, "ltp": ltp, **extra, "levels": {**BASE["levels"], **(levels or {})}}


def test_holds_with_the_rule_stop_even_when_the_stop_risks_more_than_the_budget():
    a = verdict_for({**BASE, "risk": {"one_r": 3000.0}})
    assert a["action"] == "HOLD" and a["stop"] == 106 and a["headline"] == "Hold — stop 106.00 · T1 188.00"


def test_no_tighten_and_no_limit_exit_exist():
    for ltp in (150, 140, 120):          # open loss far beyond any budget: still only the rule stop decides
        a = verdict_for({**at(ltp), "risk": {"one_r": 100.0}})
        assert a["action"] == "HOLD" and a["stop"] == 106


def test_exits_at_the_stop_and_at_the_trailing_stop():
    assert verdict_for(at(105))["action"] == "EXIT"
    trailed = verdict_for(at(170, {"trailing_stop": 175}))
    assert trailed["action"] == "EXIT" and trailed["headline"] == "Exit — LTP 170.00 is 5.00 (2.9%) past the trailing stop 175.00"


def test_t1_on_a_single_lot_is_never_book_part():
    a = verdict_for(at(190))
    assert a["action"] == "HOLD" and a["reason"] == "TARGET_REACHED_SINGLE_LOT"
    # T-2225: the stop is the stop in force (106 here); the move to cost after T1 is advice, never the stop
    assert a["headline"] == "T1 reached: stop 106.00 · advice: move it to cost 152.75 · next T2 220.00"
    assert a["stop"] == 106 and a["advised_stop"] == 152.75
    trailed = verdict_for(at(190, {"trailing_stop": 160}))
    assert trailed["stop"] == 160 and trailed["advised_stop"] is None
    assert trailed["headline"] == "T1 reached: stop 160.00 · next T2 220.00"


def test_book_part_only_with_two_or_more_lots():
    a = verdict_for(at(190, quantity=130, lots=2))
    assert a["action"] == "BOOK"
    assert a["headline"] == "Book part at T1; keep the rest with stop 106.00 · advice: move it to cost 152.75 · next T2 220.00"


def test_all_targets_reached_exits():
    assert verdict_for(at(261))["action"] == "EXIT"


def test_levels_stay_anchored_to_the_first_entry_when_size_is_added():
    """Averaging up moves avg_price, never the stop or targets: T1 'keep' stays the first entry, not the new average."""
    one = verdict_for(at(190))
    added = verdict_for(at(190, avg_price=170.0, quantity=130, lots=2))
    assert one["advised_stop"] == 152.75 and added["advised_stop"] == 152.75


def test_t2225_the_verdict_names_the_stop_in_force_and_the_move_to_cost_as_advice():
    """Live 29 Oct, NIFTY NOV 22500 CE (2 lots, first entry 548.90, core trail 529.80 in force, T1 601.30 reached at
    644.55): the verdict said "keep the rest with stop 548.90" while Trades and the Desk showed 529.80. SIMULATED."""
    p = {"avg_price": 504.95, "anchor_entry": 548.9, "quantity": 130, "lots": 2, "lot_size": 65, "ltp": 644.55,
         "levels": {"stop": 471.9, "trailing_stop": 529.8, "targets": [601.3, 648.25, 697.0]},
         "level_sources": {"in_force": {"stop": 529.8, "source": "MIA_RULE", "label": "the rule stop"}}}
    a = verdict_for(p)
    assert a["action"] == "BOOK" and a["stop"] == 529.8 and a["advised_stop"] == 548.9
    assert a["headline"] == "Book part at T1; keep the rest with stop 529.80 · advice: move it to cost 548.90 · next T2 648.25"
    # your own plan stop is the stop in force: the verdict measures it and the exit names it
    mine = {**p, "ltp": 560.0, "level_sources": {"in_force": {"stop": 565.0, "source": "USER_PLAN", "label": "your plan stop"}}}
    out = verdict_for(mine)
    assert out["action"] == "EXIT" and out["stop"] == 565.0
    assert out["headline"] == "Exit — LTP 560.00 is 5.00 (0.9%) past your plan stop 565.00"
    # a short: the stop is above the price, cost below the stop
    short = {"avg_price": 100.0, "anchor_entry": 100.0, "quantity": -130, "lots": 2, "ltp": 85.0,
             "levels": {"stop": 120.0, "targets": [90.0, 80.0]},
             "level_sources": {"in_force": {"stop": 120.0, "source": "MIA_RULE"}}}
    sv = verdict_for(short)
    assert sv["stop"] == 120.0 and sv["advised_stop"] == 100.0 and "advice: move it to cost 100.00" in sv["headline"]


def test_unknown_inputs_give_no_verdict():
    assert verdict_for({**BASE, "ltp": None}) is None
    assert verdict_for({**BASE, "levels": {"targets": [1]}}) is None


def test_sizing_is_information_only():
    # T-887 (owner 16 Oct: no personal rules): facts only; a 1R a caller still passes is ignored (no lot count, no
    # OVER_BUDGET / SKIP_SIZE flag, no text)
    s = sizing_for({**BASE, "risk": {"one_r": 3000.0}, "kind": "OPTION"})
    assert s == {"risk_at_stop": s["risk_at_stop"], "one_lot_risk": round(46.75 * 65, 2)}
    big = sizing_for({**BASE, "avg_price": 110.0, "quantity": 650, "risk": {"one_r": 1000.0}, "kind": "OPTION"})
    assert big == {"risk_at_stop": round(4 * 650, 2), "one_lot_risk": round(4 * 65, 2)}
    unknown = sizing_for({**BASE, "levels": {}, "risk": {"per_trade_limit": 999}})   # no stop: unknown, never a guess
    assert unknown == {"risk_at_stop": None, "one_lot_risk": None}

def test_en_in_grouping_helper_still_matches_the_browser():
    assert _indian(1234567.891) == "12,34,567.89"
