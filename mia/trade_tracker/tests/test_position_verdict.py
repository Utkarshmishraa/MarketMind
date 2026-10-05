"""T-229 §2.7: the Tracker's server-side verdict is the same rule as Athena's positionAdvice.

The cases are those of athena/app/client/tests/position-advice.test.js (same inputs, same expectations), plus exact
headlines so the words the two UIs show cannot drift apart. Advice on the user's own position only; no orders.
"""
from __future__ import annotations

import pytest

from trade_tracker.personal_trades import _indian, verdict_for

# The 5 Oct position: NIFTY 6th w OCT 22400 CE, 65 at 152.75; rule stop 106, targets 188/220/260; limit Rs 1,500.
BASE = {"avg_price": 152.75, "quantity": 65, "ltp": 161.5,
        "levels": {"stop": 106, "targets": [188, 220, 260]},
        "risk": {"rupees_to_stop": 3038.75, "per_trade_limit": 1500, "within_limit": False, "reward_risk_t1": 0.75}}


def at(ltp, levels=None, **extra):
    return {**BASE, "ltp": ltp, **extra, "levels": {**BASE["levels"], **(levels or {})}}


def test_tightens_to_the_stop_that_keeps_the_loss_inside_the_limit():
    a = verdict_for(BASE)
    assert a["action"] == "TIGHTEN"
    assert a["stop"] == pytest.approx(152.75 - 1500 / 65, abs=1e-6)
    assert "129.67" in a["headline"]
    assert a["headline"] == ("Hold with a tighter stop 129.67 — the rule stop 106.00 risks ₹3,038.75, "
                             "above the ₹1,500.00 limit · T1 188.00")


def test_holds_when_the_rule_stop_is_within_the_limit():
    a = verdict_for({**BASE, "risk": {**BASE["risk"], "within_limit": True}})
    assert a["action"] == "HOLD" and a["headline"] == "Hold — stop 106.00 · T1 188.00"


def test_exits_at_the_stop_and_at_the_trailing_stop():
    assert verdict_for(at(105))["action"] == "EXIT"
    trailed = verdict_for(at(170, {"trailing_stop": 175}))
    assert trailed["action"] == "EXIT" and "trailing stop" in trailed["headline"]
    assert trailed["headline"] == "Exit — LTP 170.00 is at or through the trailing stop 175.00"


def test_exits_when_the_open_loss_already_exceeds_the_limit():
    a = verdict_for(at(125))
    assert a["action"] == "EXIT" and "per-trade limit" in a["headline"]
    assert a["headline"] == "Exit — open loss −₹1,803.75 is beyond the per-trade limit ₹1,500.00"


def test_books_part_after_t1_and_all_of_it_after_the_last_target():
    t1 = verdict_for(at(190))
    assert t1["action"] == "BOOK" and t1["stop"] == 152.75
    assert t1["headline"] == "Book part at T1; keep the rest with stop 152.75 (entry) · next T2 220.00"
    assert verdict_for(at(265))["action"] == "EXIT"


def test_reads_a_short_position_the_other_way_round():
    short = {"avg_price": 100, "quantity": -50, "ltp": 95, "levels": {"stop": 110, "targets": [90]}, "risk": {}}
    assert verdict_for(short)["action"] == "HOLD"
    assert verdict_for({**short, "ltp": 111})["action"] == "EXIT"
    assert verdict_for({**short, "ltp": 89})["action"] == "EXIT"


def test_returns_none_without_levels_or_ltp():
    assert verdict_for({**BASE, "ltp": None}) is None
    assert verdict_for({**BASE, "levels": None}) is None


def test_indian_grouping_matches_the_browser():
    assert _indian(123456.789) == "1,23,456.79" and _indian(1500) == "1,500.00" and _indian(999.5) == "999.50"
    assert _indian(12345678) == "1,23,45,678.00"
