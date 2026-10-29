"""T-348: equivalent no-cost sizing inputs share the same whole-lot floor across service layers."""

from __future__ import annotations

import pytest

from orchestrator import risk_budget
from market_contracts import daily_budget
from orchestrator.ideas.levels import risk_block
from trade_tracker.personal_rules import sizing_for


@pytest.mark.parametrize("one_r,expected_lots", [(499.0, 0), (1_000.0, 2), (1_499.0, 2)])
def test_no_cost_whole_lot_sizing_parity(one_r: float, expected_lots: int) -> None:
    entry, stop, lot_size, quantity = 100.0, 95.0, 100, 300
    cfg = {
        "risk_pct": 1.0,
        "daily_limit_r": 3,
        "max_capital_per_trade_pct": 100,
        "confirmed_by_user": True,
        "allowance": {"include_costs": False, "include_slippage": False},
        "expectancy": {"wilson_z": 1.96, "kelly_fraction": 0.25},
    }
    budget = risk_budget.build_budget(
        cfg,
        {"base": one_r * 100, "source": "TEST", "live_cash": 1_000_000.0, "unavailable": {}, "notes": []},
    )
    daily = daily_budget.compute(budget["one_r"], budget["daily_limit_r"], [], {}, None)

    idea = risk_block(entry, stop, [110.0], quantity, lot_size, {"entry": {}}, "test", one_r=one_r)
    personal = sizing_for({
        "levels": {"stop": stop}, "risk": {"one_r": one_r}, "avg_price": entry,
        "quantity": quantity, "lot_size": lot_size, "kind": "OPTION",
    })
    full = risk_budget.idea_sizing(
        budget, cfg, entry=entry, stop=stop, lot_size=lot_size, kind="OPTION", side="BUY",
        daily=daily, costs=risk_budget.load_costs(),
    )

    # T-887 (owner 16 Oct: no personal rules): an old caller's 1R gives no lot count in either layer any more; both
    # layers agree on the rupee facts (5 points x 100 = 500 per lot, 1,500 for 300 held)
    assert "lots_that_fit" not in idea and "lots_that_fit" not in personal
    assert idea["one_lot_risk"] == personal["one_lot_risk"] == 500.0
    assert idea["risk_at_stop"] == personal["risk_at_stop"] == 1500.0
    # T-882: the risk budget's own sizing has no 1R any more: no lots by risk, the fit is the floored Kite-cash fit
    assert budget["one_r"] is None and "lots_that_fit_by_risk" not in full
    assert full["lots_that_fit"] == full["lots_that_fit_by_cash"] == int(1_000_000.0 // full["cash_per_lot"])
