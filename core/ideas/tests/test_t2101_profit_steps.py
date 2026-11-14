"""T-2101 (owner 28 Oct 2026): the Trades card shows, per lot, the premium at which each profit step is reached (T1-T3
and +Rs 1,000 / +Rs 2,500 per lot): exact arithmetic from the average, the lot size and the round-trip charges; and the
underlying spot that would roughly give it (delta approximation, labelled "approx., changes with IV and time").
SIMULATED leg, fixed clock. Fails on the old code: option_guide had no profit_steps."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

from ideas import option_guide as og
from shared.contracts import option_facts

NOW = datetime.combine(date(2026, 10, 28), time(11, 0), og.IST)
CFG = option_facts.load_config()
COSTS = CFG["costs"]
LEG = dict(avg=420.0, lot=65.0, ltp=431.0, targets=[470.0, 510.0, 560.0], costs=COSTS, cfg=CFG, now=NOW, side="BUY",
           option_type="CE", strike=25000.0, expiry=date(2026, 11, 24), spot=25010.0, iv_pct=13.0, symbol="NIFTY",
           exchange="NFO")


def net(sell: float, buy: float = 420.0, lot: float = 65.0) -> float:
    return (sell - buy) * lot - option_facts.round_trip_costs(buy, sell, lot, COSTS, "NFO", "NIFTY")


def test_target_steps_are_the_targets_with_their_net_per_lot():
    out = option_facts.profit_steps(**LEG)
    targets = [s for s in out["steps"] if s["kind"] == "TARGET"]
    assert [s["label"] for s in targets] == ["T1", "T2", "T3"] and [s["premium"] for s in targets] == [470.0, 510.0, 560.0]
    for s in targets:
        assert s["net_per_lot"] == pytest.approx(net(s["premium"]), abs=0.01)


@pytest.mark.parametrize("rupees", [1000, 2500])
def test_rupee_step_premium_is_the_first_tick_that_nets_the_step_after_charges(rupees):
    step = next(s for s in option_facts.profit_steps(**LEG)["steps"] if s.get("rupees_per_lot") == rupees)
    assert net(step["premium"]) >= rupees > net(round(step["premium"] - 0.05, 2))
    assert step["net_per_lot"] == pytest.approx(net(step["premium"]), abs=0.01)
    # charges are counted: the step premium is above the no-cost answer avg + rupees / lot
    assert step["premium"] > 420.0 + rupees / 65.0


def test_underlying_level_is_the_delta_approximation_and_labelled():
    out = option_facts.profit_steps(**LEG)
    years = option_facts.years_between(NOW, date(2026, 11, 24), index=True)
    delta = option_facts.bs_delta(25010.0, 25000.0, years, 0.13, CFG["model"]["risk_free_rate"], "CE")
    t1 = out["steps"][0]
    assert t1["underlying_approx"] == pytest.approx(25010.0 + (470.0 - 431.0) / delta, abs=0.1)
    assert out["underlying_label"] == "approx., changes with IV and time"


def test_missing_iv_keeps_the_exact_premiums_and_says_why_no_underlying():
    out = option_facts.profit_steps(**{**LEG, "iv_pct": None})
    assert all(s["underlying_approx"] is None for s in out["steps"]) and "underlying" in out["unavailable"]
    assert len(out["steps"]) == 5


def test_a_sold_leg_gets_no_steps():
    out = option_facts.profit_steps(**{**LEG, "side": "SELL"})
    assert out["steps"] == [] and "bought option" in out["unavailable"]["steps"]


def test_break_even_still_solves_to_net_zero():
    be = option_facts._break_even_premium(420.0, 65.0, COSTS)
    assert abs(((be - 420.0) * 65.0) - option_facts.round_trip_costs(420.0, be, 65.0, COSTS)) < 0.01
