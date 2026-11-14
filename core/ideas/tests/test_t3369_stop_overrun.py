"""T-3369 (board review 12 Nov 2026, risk-costs F2): "loss at stop" was a best case. A stop exit is a market order sent
once the level trades, so it fills beyond the level: the T-3132 cost audit measured a mean overrun of 0.042 R on initial
stops (n 182, worst 0.73 R) and 0.068 R on trailing stops (n 335, worst 1.08 R), and the owner's real index market orders
cost 0.27 % of premium per side more than the quoted half-spread (config/friction_table.json execution_excess). Old
code: the card's all-in loss, Room today / open risk, the paper ledger and the backtest priced the stop side at the
half-spread only, so every rupee figure at the stop was the best case.

Synthetic numbers on the committed config (costs.yaml stop_exit, the friction table); nothing reaches Kite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import option_charges as oc
from ideas import risk_budget
from ideas.paper_ledger import cost_base
from shared.contracts import daily_budget, risk_config

COSTS = oc.load_costs()
OVER = COSTS["stop_exit"]["overrun_r"]
EXCESS = oc.execution_excess_pct(True)
IST = timezone(timedelta(hours=5, minutes=30))


def test_the_measured_values_are_in_config_with_their_sample():
    assert OVER["STOP_HIT"] == {"mean": 0.042, "max": 0.73, "n": 182}
    assert OVER["TRAILING_STOP_HIT"] == {"mean": 0.068, "max": 1.08, "n": 335}
    assert COSTS["stop_exit"]["status"] == "UNCALIBRATED"
    assert EXCESS == 0.27 and oc.execution_excess_pct(False) == 0.0   # stock limit orders: not charged by the table


def test_stop_exit_is_the_larger_of_half_spread_and_overrun_plus_index_excess():
    # NIFTY option, stop 50 with R 50: overrun 0.042 x 50 = 2.10 beats a 0.10 half-spread; + 0.27 % of 50
    got = oc.stop_exit_per_unit(50.0, 0.10, 50.0, COSTS, "NIFTY26N2525000PE")
    assert got["per_unit"] == pytest.approx(2.10 + 50 * EXCESS / 100)
    assert "0.042 R" in got["basis"] and "n 182" in got["basis"] and "UNCALIBRATED" in got["basis"]
    # a stock option: no execution excess; a wide half-spread wins over a small overrun (no double count)
    stock = oc.stop_exit_per_unit(4.0, 0.50, 1.0, COSTS, "IDEA26NOV10CE")
    assert stock["per_unit"] == 0.50 and stock["excess_per_unit"] == 0.0
    assert oc.stop_exit_per_unit(50.0, 0.10, 50.0, {}, "NIFTY") is None      # no measured block: UNAVAILABLE, never 0


def test_card_loss_at_stop_carries_the_measured_stop_exit():
    """Old code: slippage_per_lot = (half at entry + half at stop) x lot = (0.05 + 0.05) x 75 = 7.50."""
    cfg = risk_config.load_config()
    budget = {"one_r": 50000.0, "confirmed": True, "live_cash": 1000000.0}
    card = {"kind": "OPTION", "side": "BUY", "entry": 100.0, "stop": 50.0, "targets": [200.0],
            "contract": {"lot_size": 75, "exchange": "NFO", "tradingsymbol": "NIFTY26N2525000PE"}}
    out = risk_budget.item_sizing(budget, cfg, card, spread=0.05, costs=COSTS)
    expected = round((0.05 + 0.042 * 50 + 50 * EXCESS / 100) * 75, 2)
    assert out["slippage_per_lot"] == expected and expected > 7.50
    assert out["loss_per_lot_all_in"] == round(50 * 75 + out["costs_per_lot"] + expected, 2)
    assert "overrun 0.042 R" in out["stop_exit_basis"]


def _leg(**extra):
    return {"status": "OPEN", "name": "NIFTY 25000 PE", "side": "BUY", "kind": "OPTION", "exchange": "NFO",
            "tradingsymbol": "NIFTY26N2525000PE", "realised_gross": 0.0, "partial_exit_charges": 0.0,
            "entry_charges": 20.0, "avg_entry": 100.0, "open_quantity": 75, "current_stop": 50.0, **extra}


def test_room_today_leg_at_stop_pays_the_overrun_but_a_settlement_does_not():
    half = oc.slippage_per_unit(50.0, None, COSTS, None, "NIFTY26N2525000PE")
    at = daily_budget.leg_at_stop(_leg(), COSTS)
    assert at["exit_slippage"] == round((max(half, 0.042 * 50) + 50 * EXCESS / 100) * 75, 2)
    assert "overrun" in at["exit_slippage_basis"]
    settled = daily_budget.leg_at_stop(_leg(), COSTS, settled=True)
    assert settled["exit_slippage"] == round(half * 75, 2)      # a settle price is no market order
    profit = daily_budget.leg_at_stop(_leg(current_stop=120.0), COSTS)   # a trailed stop: no initial risk on the leg
    assert profit["exit_slippage"] == round((oc.slippage_per_unit(120.0, None, COSTS, None, "NIFTY26N2525000PE")
                                             + 120 * EXCESS / 100) * 75, 2)


def test_paper_cost_base_4_charges_an_unquoted_stop_exit_and_older_sessions_keep_theirs():
    assert cost_base("2026-11-16")["version"] == "paper_costs/4" and cost_base("2026-11-13")["version"] == "paper_costs/3"
    at = datetime(2026, 11, 16, 11, 0, tzinfo=IST)
    kw = dict(risk=50.0, symbol="NIFTY26N2525000PE", at_entry=at, at_exit=at, stop_exit="STOP_HIT")
    new = oc.trade_net(100.0, 50.0, 75, oc.costs_on_base(COSTS, cost_base("2026-11-16")), **kw)
    old = oc.trade_net(100.0, 50.0, 75, oc.costs_on_base(COSTS, cost_base("2026-11-13")), **kw)
    half = oc.slippage_per_unit(50.0, None, oc.costs_on_base(COSTS, cost_base("2026-11-13")), None,
                                "NIFTY26N2525000PE", at)
    # T-3370: paper_costs/4 also charges the entry (an index market order) the measured excess; the stop side holds it once
    assert new["slippage"] - old["slippage"] == pytest.approx(
        (max(half, 2.10) + 50 * EXCESS / 100 - half + 100 * EXCESS / 100) * 75, abs=0.02)
    quoted = oc.trade_net(100.0, 50.0, 75, oc.costs_on_base(COSTS, cost_base("2026-11-16")), exit_quoted=True, **kw)
    plain = oc.trade_net(100.0, 50.0, 75, oc.costs_on_base(COSTS, cost_base("2026-11-16")), exit_quoted=True,
                         **{**kw, "stop_exit": None})
    assert quoted["costs_rupees"] == plain["costs_rupees"]      # a stop priced from a quote already holds its overrun


def test_backtest_stop_at_its_level_pays_the_overrun():
    from backtest.outcomes import label_walked_exit
    at = datetime(2026, 11, 16, 11, 0, tzinfo=IST)
    costs = oc.backtest_costs(COSTS)
    rules = {"symbol": "NIFTY26N2525000PE"}
    stop = label_walked_exit(100.0, 50.0, 200.0, 50.0, "STOP", at, 75, at, costs, rules)
    other = label_walked_exit(100.0, 50.0, 200.0, 50.0, "TIME", at, 75, at, costs, rules)
    assert stop["cost_rupees"] > other["cost_rupees"]           # old code: equal (the stop paid only its half-spread)
