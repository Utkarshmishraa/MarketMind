"""T-1157: option charges use the fee schedule valid on the trade date (costs.yaml ``schedules``).

Documented change: STT on option sale 0.10 % -> 0.15 % for contracts entered on or after 1 Apr 2026 (NSE/FATAX/73524).
Before the earliest documented schedule (1 Jun 2016 since T-2496) a trade is priced at current fees and labelled
SCENARIO_CURRENT_FEES. Synthetic prices only; no Kite, no orders."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

import option_charges
from shared.session import IST
from shared.contracts.bar import Bar
from backtest.outcomes import label_option_trade
from option_charges import costs_for
from option_charges import load_costs

COSTS = load_costs()
NIFTY = "NIFTY26MAR25000CE"


def _stt(day: date) -> float:
    dated, _ = option_charges.schedule_for(COSTS, day)
    return costs_for(100.0, 120.0, 75, 1, dated, symbol=NIFTY)["stt"]


def test_both_sides_of_the_stt_change_select_their_own_schedule():
    before, sched_before = option_charges.schedule_for(COSTS, date(2026, 3, 31))
    after, sched_after = option_charges.schedule_for(COSTS, date(2026, 4, 1))
    assert sched_before == {"id": "fees-2026-03-01", "basis": "DATED"}
    assert sched_after == {"id": "fees-2026-04-01", "basis": "DATED"}
    assert before["stt"]["sell_side_pct_of_premium"] == 0.10 and after["stt"]["sell_side_pct_of_premium"] == 0.15
    assert _stt(date(2026, 3, 31)) == pytest.approx(120.0 * 75 * 0.10 / 100)
    assert _stt(date(2026, 4, 1)) == pytest.approx(120.0 * 75 * 0.15 / 100)
    # only the changed rates differ; the shared config is never mutated
    assert before["exchange"] == after["exchange"] and COSTS["stt"]["sell_side_pct_of_premium"] == 0.15


def test_bse_venue_keeps_its_rate_inside_a_dated_schedule():
    dated, _ = option_charges.schedule_for(COSTS, date(2026, 3, 10))
    out = costs_for(100.0, 120.0, 20, 1, dated, symbol="SENSEX26MAR82000CE")
    assert out["venue"] == "BSE" and out["stt"] == pytest.approx(120.0 * 20 * 0.10 / 100)


def test_a_date_before_any_documented_schedule_is_a_labelled_current_fee_scenario():
    dated, sched = option_charges.schedule_for(COSTS, date(2016, 5, 2))   # T-2496: schedules reach back to 1 Jun 2016
    assert sched == {"id": "fees-2026-04-01", "basis": option_charges.SCENARIO_CURRENT}
    assert dated is COSTS


def test_undated_or_missing_config_is_labelled_not_guessed():
    plain = {k: v for k, v in COSTS.items() if k != "schedules"}
    assert option_charges.schedule_for(plain, date(2026, 3, 31))[1]["basis"] == "UNDATED"
    assert option_charges.schedule_for({}, date(2026, 3, 31)) == ({}, {"id": None, "basis": "UNAVAILABLE"})


def test_every_dated_schedule_cites_a_primary_source_with_a_retrieved_date():
    for entry in COSTS["schedules"]["history"]:
        assert entry["effective_from"] < entry["until"]
        assert entry["sources"] and all(s["url"].startswith("https://") and s["retrieved"] for s in entry["sources"])


@pytest.mark.parametrize("day,stt_pct,basis", [(date(2026, 3, 30), 0.10, "DATED"), (date(2026, 4, 6), 0.15, "DATED"),
                                               (date(2025, 1, 6), 0.10, "DATED"),   # T-2496: fees-2024-10-01
                                               (date(2016, 5, 2), 0.15, option_charges.SCENARIO_CURRENT)])
def test_the_replay_labeller_prices_each_trade_by_its_trade_date(day, stt_pct, basis):
    t0 = datetime(day.year, day.month, day.day, 9, 30, tzinfo=IST)
    bars = [Bar(t0 + timedelta(minutes=i), o, h, l, c, 100) for i, (o, h, l, c) in
            enumerate([(100, 101, 99, 100), (100, 121, 100, 120)])]
    out = label_option_trade(100.0, 90.0, [120.0], 75, bars, t0, COSTS, {"symbol": NIFTY})
    assert out["outcome"] == "T1_BEFORE_STOP"
    assert out["costs"]["stt"] == pytest.approx(120.0 * 75 * stt_pct / 100)
    assert out["costs"]["fee_schedule"]["basis"] == basis
