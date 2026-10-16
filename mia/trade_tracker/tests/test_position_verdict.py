"""R-083 / T-253: THE verdict (server side): HOLD / BOOK / EXIT from the technical stop, trail and targets only.

Replaces the old parity test with the client positionAdvice (deleted with the TIGHTEN rule and the per-trade limit
stop). Advice on the user's own position; no orders. Sizing is separate information (sizing_for)."""
from __future__ import annotations

from trade_tracker.personal_trades import _indian, sizing_for, verdict_for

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
    assert trailed["action"] == "EXIT" and trailed["headline"] == "Exit — LTP 170.00 is at or through the trailing stop 175.00"


def test_t1_on_a_single_lot_is_never_book_part():
    a = verdict_for(at(190))
    assert a["action"] == "HOLD" and a["reason"] == "TARGET_REACHED_SINGLE_LOT"
    assert a["headline"] == "T1 reached: trail stop at 152.75 · next T2 220.00" and a["stop"] == 152.75
    trailed = verdict_for(at(190, {"trailing_stop": 160}))
    assert trailed["stop"] == 160 and "trail stop at 160.00" in trailed["headline"]


def test_book_part_only_with_two_or_more_lots():
    a = verdict_for(at(190, quantity=130, lots=2))
    assert a["action"] == "BOOK" and a["headline"] == "Book part at T1; keep the rest with stop 152.75 · next T2 220.00"


def test_all_targets_reached_exits():
    assert verdict_for(at(261))["action"] == "EXIT"


def test_levels_stay_anchored_to_the_first_entry_when_size_is_added():
    """Averaging up moves avg_price, never the stop or targets: T1 'keep' stays the first entry, not the new average."""
    one = verdict_for(at(190))
    added = verdict_for(at(190, avg_price=170.0, quantity=130, lots=2))
    assert one["stop"] == 152.75 and added["stop"] == 152.75


def test_unknown_inputs_give_no_verdict():
    assert verdict_for({**BASE, "ltp": None}) is None
    assert verdict_for({**BASE, "levels": {"targets": [1]}}) is None


def test_sizing_is_information_only():
    # T-400: the budget is 1R (design example 1: 3,000), never a guardrail rupee test value
    s = sizing_for({**BASE, "risk": {"one_r": 3000.0}, "kind": "OPTION"})
    assert s["one_lot_risk"] == round(46.75 * 65, 2) and s["lots_that_fit"] == 0 and s["flag"] == "SKIP_SIZE"
    assert s["text"] == "skip: one lot is above 1R"
    big = sizing_for({**BASE, "avg_price": 110.0, "quantity": 650, "risk": {"one_r": 1000.0}, "kind": "OPTION"})
    assert big["lots_that_fit"] == 3 and big["flag"] == "OVER_BUDGET" and big["text"] == "over 1R: 3 lots fit"
    assert big["risk_at_stop"] == round(4 * 650, 2)
    ok = sizing_for({**BASE, "avg_price": 110.0, "quantity": 65, "risk": {"one_r": 1000.0}, "kind": "OPTION"})
    assert ok["flag"] is None and ok["lots_that_fit"] == 3
    unknown = sizing_for({**BASE, "risk": {"per_trade_limit": 999}})       # a stale key revives nothing
    # T-882: no personal 1R exists: facts only, no budget label
    assert (unknown["lots_that_fit"] is None and unknown["reason"] == "no personal 1R (T-882): facts only"
            and unknown["budget_label"] is None)


def test_en_in_grouping_helper_still_matches_the_browser():
    assert _indian(1234567.891) == "12,34,567.89"
