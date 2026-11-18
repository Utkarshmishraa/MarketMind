"""T-3715: an option rule's trade row carries its stop/target path figures (MAE and MFE in R, the exit time) for the
metrics pack. Fields only: the outcome, the rupees and every other field are unchanged.

Fixed synthetic bars on a fixed date; no market data, no Kite, no orders.
"""
from __future__ import annotations

from datetime import date, datetime, time

from option_charges import costs_on_base, load_costs
from shared.contracts.bar import Bar
from shared.contracts.option_contract import Contract
from shared.session import IST
from backtest.core import engine
from backtest.outcomes import label_option_trade
from backtest.splits import load_validation

DAY = date(2026, 10, 1)
COSTS = costs_on_base(load_costs(), None)
RULES = {"ambiguous_bar_rule": "stop_first", "bar_interval_minutes": 5, "symbol": "X26OCT100CE"}
ENTRY, STOP, T1 = 100.0, 80.0, 115.0
ENTRY_AT = datetime(2026, 10, 1, 10, 0, tzinfo=IST)


def b(hh, mm, o, h, l, c):
    return Bar(datetime.combine(DAY, time(hh, mm), IST), o, h, l, c, 1)


def test_a_touch_exits_at_the_touch_bar_and_no_touch_at_the_end_of_the_last_bar():
    touched = [b(10, 0, 100, 104, 95, 103), b(10, 5, 103, 116, 101, 114)]
    hit = label_option_trade(ENTRY, STOP, [T1], 100, touched, ENTRY_AT, COSTS, RULES)
    assert engine.path_exit_at(hit, touched) == datetime(2026, 10, 1, 10, 5, tzinfo=IST).isoformat()
    walked = [b(10, 0, 100, 104, 95, 103), b(10, 5, 103, 106, 99, 104)]
    held = label_option_trade(ENTRY, STOP, [T1], 100, walked, ENTRY_AT, COSTS, RULES)
    assert held["outcome"] == "NEITHER" and held["first_touch_at"] is None
    assert engine.path_exit_at(held, walked) == datetime(2026, 10, 1, 10, 10, tzinfo=IST).isoformat()
    assert engine.path_exit_at(label_option_trade(ENTRY, STOP, [T1], 100, [], ENTRY_AT, COSTS, RULES), []) is None


def test_the_trade_row_carries_mae_mfe_and_exit_time():
    contract = Contract("X26OCT100CE", 1, "X", date(2026, 10, 27), 100.0, "CE", 100)
    bars = [b(10, 0, 100, 104, 95, 103), b(10, 5, 103, 106, 99, 104)]
    labelling = load_validation()["labelling"]
    row = engine._trade("MODELLED", "5minute", "X", "STAGED_BREAKOUT", "CE", DAY, ENTRY_AT, ENTRY, STOP, [T1],
                        contract, bars, 5, COSTS, labelling, 1, {})
    label = label_option_trade(ENTRY, STOP, [T1], 100, bars, ENTRY_AT, COSTS, RULES)
    assert (row["mae_r"], row["mfe_r"]) == (label["mae_r"], label["mfe_r"])
    assert row["exit_at"] == datetime(2026, 10, 1, 10, 10, tzinfo=IST).isoformat()
    assert row["mae_r"] == 0.25 and row["mfe_r"] == 0.3
    assert row["net_rupees"] == label["net_rupees"] and row["outcome"] == label["outcome"]
