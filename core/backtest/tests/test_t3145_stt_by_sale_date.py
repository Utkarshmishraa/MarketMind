"""T-3145 (owner rule: no assumed values): the securities transaction tax is levied on the SALE at the rate of the day
the sale is executed (NSE/FATAX/73524: the new rates apply to "transactions executed on the Exchange on or after April 1,
2026", read 6 Nov 2026). Old code priced a whole round trip on its entry date's schedule, so an option bought on 31 Mar
2026 and sold on 1 Apr 2026 paid the old 0.10 % STT instead of 0.15 %. Every other rate stays the entry date's.
Synthetic prices only; no Kite, no orders."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

import option_charges
from backtest.outcomes import label_option_trade, label_walked_exit
from shared.session import IST
from shared.contracts.bar import Bar
from option_charges import load_costs

COSTS = load_costs()
NIFTY = "NIFTY26APR25000CE"
BUY_AT = datetime(2026, 3, 31, 15, 0, tzinfo=IST)
SOLD_AT = datetime(2026, 4, 1, 9, 20, tzinfo=IST)


def test_a_trade_open_across_the_stt_change_pays_the_sale_dates_stt():
    bars = [Bar(BUY_AT, 100, 101, 99, 100, 100), Bar(SOLD_AT - timedelta(minutes=1), 100, 121, 100, 120, 100)]
    out = label_option_trade(100.0, 90.0, [120.0], 75, bars, BUY_AT, COSTS, {"symbol": NIFTY})
    assert out["outcome"] == "T1_BEFORE_STOP"
    assert out["costs"]["stt"] == pytest.approx(120.0 * 75 * 0.15 / 100)   # old code: 0.10 % (the entry's schedule)
    assert out["costs"]["fee_schedule"]["id"] == "fees-2026-03-01"           # the other rates: the entry date's
    assert out["costs"]["fee_schedule"]["sale_id"] == "fees-2026-04-01"
    walked = label_walked_exit(100.0, 90.0, 120.0, 120.0, "TARGET", SOLD_AT, 75, BUY_AT, COSTS, {"symbol": NIFTY})
    assert walked["costs"]["stt"] == pytest.approx(120.0 * 75 * 0.15 / 100)


def test_a_same_day_trade_and_the_other_rates_are_unchanged():
    dated, info = option_charges.schedule_for_trade(COSTS, date(2026, 3, 31), date(2026, 3, 31))
    assert (dated, info) == option_charges.schedule_for(COSTS, date(2026, 3, 31)) and "sale_id" not in info
    across, info = option_charges.schedule_for_trade(COSTS, date(2026, 3, 31), date(2026, 4, 1))
    entry_only, _ = option_charges.schedule_for(COSTS, date(2026, 3, 31))
    assert across["stt"] == COSTS["stt"] and across["futures"]["stt_sell_pct"] == COSTS["futures"]["stt_sell_pct"]
    assert {k: v for k, v in across.items() if k not in ("stt", "futures")} == \
           {k: v for k, v in entry_only.items() if k not in ("stt", "futures")}
    assert option_charges.schedule_for_trade(COSTS, date(2026, 3, 31), None) == option_charges.schedule_for(
        COSTS, date(2026, 3, 31))
