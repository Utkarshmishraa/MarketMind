"""T-3370 (board review 12 Nov 2026, risk-costs F3): paper and backtest index option trades charged less than the owner's
real fills. Measured (config/friction_table.json execution_excess, the owner's completed orders): real index MARKET
orders cost 0.399 % of premium per side against a quoted half-spread of 0.129 %, an excess of 0.27 % (n 134, 14 sessions,
UNCALIBRATED). Old code charged that excess only on a modelled stop exit, so every other paper / backtest index side
paid the quoted half-spread alone. Now paper cost base paper_costs/4 (and so the backtest) charges it on every index
market-order side; a stop exit is not charged twice; stock options and live planning are unchanged.

Synthetic prices on the committed config; nothing reaches Kite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import option_charges as oc
from ideas.paper_ledger import cost_base

COSTS = oc.load_costs()
EXCESS = oc.execution_excess_pct(True)
IST = timezone(timedelta(hours=5, minutes=30))
AT = {"at_entry": datetime(2026, 11, 16, 10, 30, tzinfo=IST), "at_exit": datetime(2026, 11, 16, 13, 0, tzinfo=IST)}


def _net(base_session: str, symbol: str, **kw) -> dict:
    return oc.trade_net(100.0, 120.0, 75, oc.costs_on_base(COSTS, cost_base(base_session)), risk=30.0, symbol=symbol,
                        **AT, **kw)


def test_the_measured_excess_and_its_sample_are_labelled():
    groups = (oc.load_friction() or {})["execution_excess"]["groups"]
    assert EXCESS == 0.27 and groups["INDEX|MARKET"]["n"] == 134 and groups["INDEX|MARKET"]["sessions"] == 14
    assert COSTS["slippage"]["execution_excess"] is False          # live planning keeps the quoted spread
    assert cost_base("2026-11-16")["execution_excess"] is True and cost_base("2026-11-13")["execution_excess"] is False
    assert oc.backtest_costs(COSTS)["slippage"]["execution_excess"] is True


def test_an_index_trade_pays_the_owners_market_order_excess_on_both_sides():
    new, old = _net("2026-11-16", "NIFTY25NOV25000CE"), _net("2026-11-13", "NIFTY25NOV25000CE")
    added = (100.0 + 120.0) * EXCESS / 100 * 75
    assert new["slippage"] == pytest.approx(old["slippage"] + added, abs=0.02)
    assert new["net_rupees"] == pytest.approx(old["net_rupees"] - added, abs=0.02)
    assert new["slippage_sides"]["entry"]["execution_excess_pct"] == EXCESS
    quoted = _net("2026-11-16", "NIFTY25NOV25000CE", entry_quoted=True, exit_quoted=True)
    floor = 2 * 0.05 * 75
    assert quoted["slippage"] == pytest.approx(floor + added, abs=0.02)   # a quoted fill still paid the real excess


def test_a_stock_option_and_a_stop_exit_are_not_charged_twice():
    stock_new, stock_old = _net("2026-11-16", "RELIANCE25NOV1500CE"), _net("2026-11-13", "RELIANCE25NOV1500CE")
    assert stock_new["slippage"] == stock_old["slippage"]
    cfg = oc.costs_on_base(COSTS, cost_base("2026-11-16"))
    stop = oc.trade_net(100.0, 70.0, 75, cfg, risk=30.0, symbol="NIFTY25NOV25000CE", stop_exit="STOP_HIT", **AT)
    no_excess = {**cfg, "slippage": {**cfg["slippage"], "execution_excess": False}}
    plain = oc.trade_net(100.0, 70.0, 75, no_excess, risk=30.0, symbol="NIFTY25NOV25000CE", stop_exit="STOP_HIT", **AT)
    assert stop["slippage"] == pytest.approx(plain["slippage"] + 100.0 * EXCESS / 100 * 75, abs=0.02)   # entry only
