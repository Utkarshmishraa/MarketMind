"""T-3385 (from T-3357, board review 12 Nov 2026 risk-costs F6): ONE futures / cash-equity charges formula.
Old code: backtest.core.engine.equity_costs, collector.validation.equity_costs and tomorrow_watchlist_stretch_study.fee_pct
each computed the charges themselves and read a missing rate as 0. Now every one of them goes through
option_charges.tariff_round_trip (option_charges.tariff_charges inside), and a missing rate is unknown, never 0."""
from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

import pytest

import option_charges as oc

CORE = Path(__file__).resolve().parents[2]
COSTS = oc.load_costs()


def test_a_missing_rate_is_unknown_never_a_free_charge():
    block = {k: v for k, v in COSTS["equity_delivery"].items() if k != "stt_sell_pct"}
    assert oc.tariff_round_trip(100.0, 103.0, 10, "BUY", block, "equity_delivery") is None
    assert oc.tariff_round_trip(100.0, 103.0, 10, "BUY", {**COSTS["equity_intraday"], "slippage_pct_per_side": "x"},
                                "equity_intraday") is None
    assert oc.tariff_round_trip(100.0, 103.0, 10, "BUY", COSTS["futures"], "options") is None


def test_the_round_trip_is_the_tariff_charges_plus_the_block_slippage():
    out = oc.tariff_round_trip(2500.0, 2512.0, 40, "SELL", COSTS["equity_intraday"], "equity_intraday")
    tariff = oc.tariff_charges("EQUITY", "MIS", 2512.0 * 40, 2500.0 * 40, [2512.0 * 40, 2500.0 * 40], COSTS)
    assert out["statutory_and_broker"] == tariff["total"] and out["stt"] == round(2500.0 * 40 * 0.025 / 100, 2)
    assert out["slippage"] == round((2500.0 + 2512.0) * 40 * 0.05 / 100, 2)
    assert out["total"] == round(tariff["total"] + out["slippage"], 2)
    fut = oc.tariff_round_trip(25000.0, 25100.0, 75, "BUY", COSTS["futures"], "futures")
    assert fut["slippage"] == 0.0 and "no slippage line" in fut["slippage_basis"] and fut["segment"] == "FUTURES"


def test_the_futures_fee_percent_of_the_studies_is_the_one_formula():
    from backtest.tools.tomorrow_watchlist_stretch_study import NOTIONAL_RUPEES, fee_pct
    day = date(2026, 11, 6)
    rates = oc.schedule_for(COSTS, day)[0]["futures"]
    one = oc.tariff_round_trip(NOTIONAL_RUPEES, NOTIONAL_RUPEES, 1, "BUY", rates, "futures")
    assert fee_pct(COSTS, day) == one["statutory_and_broker"] / NOTIONAL_RUPEES * 100.0
    broken = {**COSTS, "futures": {k: v for k, v in COSTS["futures"].items() if k != "gst_pct"}, "schedules": {}}
    with pytest.raises(ValueError):
        fee_pct(broken, day)


def test_no_charge_arithmetic_copy_is_left_outside_option_charges():
    """No function named like the old copies, and no module but option_charges does arithmetic on a futures / equity rate
    key (a report line that only prints a rate is not a formula)."""
    # gst_pct is left out: the broker's auto square-off charge (broker_rules.yaml) has its own GST rate, not a tariff copy
    rate_keys = {"stt_sell_pct", "stt_buy_pct", "nse_txn_pct", "stamp_buy_pct", "sebi_rupees_per_crore"}
    found = []
    for path in CORE.rglob("*.py"):
        rel = path.relative_to(CORE).as_posix()
        if "/tests/" in f"/{rel}" or "node_modules" in rel or rel == "option_charges.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        text = {id(c) for j in ast.walk(tree) if isinstance(j, ast.JoinedStr) for c in ast.walk(j)}   # printed, not computed
        for node in ast.walk(tree):
            if id(node) in text:
                continue
            if isinstance(node, ast.FunctionDef) and node.name in ("equity_costs", "_nse_tariff"):
                found.append(f"{rel}: def {node.name}")
            if isinstance(node, ast.BinOp):
                for operand in (node.left, node.right):
                    found += [f"{rel}:{c.lineno} computes with {c.value!r}" for c in ast.walk(operand)
                              if isinstance(c, ast.Constant) and c.value in rate_keys and id(c) not in text]
    assert found == []
