"""T-373 (reopened, live 29 Oct 2026): an option card's sizing block (risk_budget.idea_sizing, sent with the case file's
GET /inbox/{event_id}) carries the premium break-even of 1 lot next to the round-trip charges at the stop, both from the
one cost helper (option_charges.round_trip, through option_facts.premium_for_net). Fails on the old code: the block had
no break_even_premium, so the Desk could not say it. SIMULATED levels; no Kite, no network, no orders."""
from __future__ import annotations

from market_contracts import option_facts
from orchestrator import risk_budget as rb

COSTS = option_facts.load_config()["costs"]
BUDGET = {"live_cash": 100000.0}
CFG = {"allowance": {}, "expectancy": {}}


def sizing(**kw):
    args = dict(entry=21.9, stop=18.05, lot_size=625, kind="OPTION", side="BUY", costs=COSTS, exchange="NFO", symbol="SIMX")
    return rb.idea_sizing(BUDGET, CFG, **{**args, **kw})


def test_the_break_even_premium_nets_zero_after_the_round_trip_charges_and_is_never_understated():
    out = sizing()
    be = out["break_even_premium"]
    assert be is not None and be > 21.9
    net = lambda sell: (sell - 21.9) * 625 - rb.round_trip_costs(21.9, sell, 625, COSTS, "NFO", "SIMX")  # noqa: E731
    assert net(be) >= 0 > net(be - 0.01)                      # rounded up to the paisa, never below the true break-even
    exact = option_facts.premium_for_net(21.9, 625, 0.0, COSTS, symbol="SIMX", exchange="NFO")
    assert abs(be - exact) < 0.01


def test_the_round_trip_at_the_stop_is_the_one_helper_and_the_stop_loss_after_charges_adds_up():
    out = sizing()
    assert out["costs_per_lot"] == rb.round_trip_costs(21.9, 18.05, 625, COSTS, "NFO", "SIMX")
    assert out["loss_per_lot_at_stop"] == round((21.9 - 18.05) * 625, 2)


def test_unknown_charges_give_no_break_even_never_a_guess():
    assert sizing(costs={})["break_even_premium"] is None
    assert sizing(entry=None)["break_even_premium"] is None   # levels missing: nothing computed
    assert sizing(kind="FUTURE", side="BUY")["break_even_premium"] is None   # charges modelled for option buying only
