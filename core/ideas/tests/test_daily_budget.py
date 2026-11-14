"""T-400.4 daily loss budget: design example 3 corrected by review M1, and the fail-closed cases."""
from __future__ import annotations

from shared.contracts import daily_budget as db
from ideas import risk_budget as rb

COSTS = __import__('option_charges').costs_on_base(rb.load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
A = {"status": "CLOSED", "name": "A", "realised_gross": -2340.00, "charges": 59.65}       # 110 -> 74, 1 lot
B = {"status": "OPEN", "name": "B", "side": "BUY", "kind": "OPTION", "realised_gross": 0.0, "entry_charges": 27.11,
     "partial_exit_charges": 0.0, "avg_entry": 120.0, "open_quantity": 65, "current_stop": 96.0}


def test_modelled_exit_charges_and_slippage_at_the_stop():
    assert db.side_charges(96.0, 65, COSTS, "SELL") == 35.59      # T-955 parts to paise: 20 + 2.22 + 0.01 + 9.36 + 4.00
    assert db.side_charges(120.0, 65, COSTS, "BUY") == 27.11
    assert db.fallback_slippage(96.0, 65, COSTS) == 31.20         # 0.48 x 65


def test_example_3_with_the_m1_correction():
    """M1: B is measured from its ENTRY 120 to the stop 96 with entry charges (the old LTP-based 1,724.28 missed it)."""
    d = db.compute(3000.0, 3, [A, B], COSTS)
    assert d["daily_budget"] == 9000.00
    assert d["realised_net"] == -2399.65
    assert d["legs"][0]["pnl_at_stop"] == -1688.22               # 1560 + 27.11 + 35.59 + 65.52 (T-3369: 0.042 R x 24 x 65)
    assert d["open_risk"] == 1688.22
    assert d["used"] == 4087.87 and d["remaining"] == 4912.13 and d["one_r_available"] == 3000.00
    assert d["used_pct"] == 45.4


def test_m1_a_loss_already_taken_is_counted_even_when_ltp_is_near_the_stop():
    """The LTP-based formula would show only 326.78 for LTP 100; the loss at the stop from entry is 1,653.90."""
    d = db.compute(3000.0, 3, [B], COSTS)
    assert d["open_risk"] == 1688.22


def test_m1_a_trailed_stop_above_entry_locks_profit_that_is_not_spent():
    trailed = {**B, "current_stop": 130.0}                         # 10 x 65 = 650 locked, minus charges: still > 0
    d = db.compute(3000.0, 3, [trailed], COSTS)
    assert d["open_risk"] == 0.0 and d["used"] == 0.0 and d["remaining"] == 9000.0


def test_partial_exit_counts_in_realised_net_after_its_charges():
    leg = {**B, "realised_gross": 300.0, "partial_exit_charges": 33.0, "open_quantity": 65}
    d = db.compute(3000.0, 3, [leg], COSTS)
    assert d["realised_net"] == 267.0 and d["used"] == round(1688.22 - 267.0, 2)


def test_unknown_charges_give_unavailable_never_gross():
    d = db.compute(3000.0, 3, [{**A, "charges": None}], COSTS)
    assert d["used"] is None and d["remaining"] is None and "charges unknown on A" in d["unavailable"]["used"]


def test_no_stop_on_an_open_leg_gives_unavailable():
    d = db.compute(3000.0, 3, [{**B, "current_stop": None}], COSTS)
    assert d["used"] is None and "no stop set on B" in d["unavailable"]["used"]


def test_tracker_unreadable_is_never_a_clean_day():
    d = db.compute(3000.0, 3, None, COSTS, "Trade Tracker unreachable (ConnectError)")
    assert d["used"] is None and d["one_r_available"] is None and "unreachable" in d["unavailable"]["used"]


def test_missing_settings_or_one_r_give_unavailable():
    assert db.compute(None, 3, [], COSTS)["daily_budget"] is None
    assert db.compute(3000.0, None, [], COSTS)["one_r_available"] is None


def test_example_5_daily_figures():
    """B exits at 95: actual charges 62.57 (fills, per-part rounding) -> net -1,687.57; then C -2,000, D -3,100."""
    b_closed = {"status": "CLOSED", "name": "B", "realised_gross": -1625.00, "charges": 62.57}
    d = db.compute(3000.0, 3, [A, b_closed], COSTS)
    assert d["realised_net"] == -4087.22 and d["remaining"] == 4912.78
    c = {"status": "CLOSED", "name": "C", "realised_gross": -2000.0, "charges": 0.0}
    d = db.compute(3000.0, 3, [A, b_closed, c], COSTS)
    assert d["remaining"] == 2912.78 and d["remaining"] < 3000
    dd = {"status": "CLOSED", "name": "D", "realised_gross": -3100.0, "charges": 0.0}
    d = db.compute(3000.0, 3, [A, b_closed, c, dd], COSTS)
    assert -d["realised_net"] == 9187.22 and -d["realised_net"] >= d["daily_budget"]
