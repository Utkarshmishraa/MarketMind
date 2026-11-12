"""T-3357 (live 12 Nov 2026 13:13 IST, /api/ideas/risk-day): with NIFTY JAN FUT and BANKNIFTY JAN FUT open, Room today's
worst-case loss (`used`), the open risk and the day's realised net were all None, because
``daily_budget.leg_at_stop`` priced the exit at the stop for options only, and one unknown open leg also hid the realised
net. Futures and cash-equity exits are now priced with the one futures / equity tariff (``option_charges.tariff_charges``,
the same formula the fills use); a rate the formula needs that is missing is unknown, never 0 (the old
``fills_basis._nse_tariff`` read it as 0). Every test here fails on the old code. Fixed inline rates, no clock."""
from __future__ import annotations

import option_charges
from shared.contracts import daily_budget
from trades import fills_basis

COSTS = {
    "slippage": {"min_rupees_per_unit_per_side": 0.05},
    "rounding": {"decimals": 2},
    "futures": {"brokerage": {"pct_per_order": 0.03, "cap_rupees_per_order": 20}, "stt_sell_pct": 0.05,
                "nse_txn_pct": 0.00183, "sebi_rupees_per_crore": 10, "stamp_buy_pct": 0.002,
                "ipft_rupees_per_crore": 0.01, "gst_pct": 18},
    "equity_intraday": {"brokerage": {"pct_per_order": 0.03, "cap_rupees_per_order": 20}, "stt_sell_pct": 0.025,
                        "stt_buy_pct": 0.0, "nse_txn_pct": 0.00307, "sebi_rupees_per_crore": 10,
                        "stamp_buy_pct": 0.003, "dp_rupees_per_sell": 0, "gst_pct": 18, "slippage_pct_per_side": 0.05},
    "bse_fo": {"futures_txn_pct": 0.0},
}
FUT = {"status": "OPEN", "name": "NIFTY JAN FUT", "kind": "FUTURE", "product": "NRML", "exchange": "NFO",
       "tradingsymbol": "NIFTY27JANFUT", "side": "BUY", "avg_entry": 25000.0, "open_quantity": 75,
       "current_stop": 24800.0, "entry_charges": 40.0, "realised_gross": 0.0, "partial_exit_charges": 0.0}


def test_a_futures_leg_has_its_loss_at_the_stop_after_the_exit_charges_and_one_tick():
    # SELL 75 @ 24,800 = 18,60,000: brokerage 20 | STT 0.05 % 930.00 | NSE 0.00183 % 34.04 | SEBI 1.86 | IPFT 0.00 |
    # GST 18 % x (20 + 34.038 + 1.86 + 0.0019) = 10.06 -> 995.96. One tick 0.05 x 75 = 3.75.
    at = daily_budget.leg_at_stop(FUT, COSTS)
    assert at["exit_charges"] == 995.96 and at["exit_slippage"] == 3.75
    assert at["pnl_at_stop"] == -16039.71                    # -15,000 - 40 - 995.96 - 3.75
    assert "UNCALIBRATED" in at["exit_slippage_basis"]


def test_a_short_future_buys_back_at_the_stop_with_stamp_and_no_stt():
    at = daily_budget.leg_at_stop({**FUT, "side": "SELL", "current_stop": 25200.0}, COSTS)
    # BUY 75 @ 25,200 = 18,90,000: brokerage 20 | stamp 0.002 % 37.80 | NSE 34.59 | SEBI 1.89 | GST 10.17 -> 104.45
    assert at["exit_charges"] == 104.45 and at["pnl_at_stop"] == -15148.20


def test_an_intraday_equity_leg_is_priced_and_a_cash_leg_without_a_product_stays_unknown():
    eq = {**FUT, "kind": "EQUITY", "product": "MIS", "exchange": "NSE", "tradingsymbol": "INFY", "avg_entry": 1500.0,
          "open_quantity": 100, "current_stop": 1480.0, "entry_charges": 25.0}
    at = daily_budget.leg_at_stop(eq, COSTS)
    # SELL 100 @ 1,480 = 1,48,000: brokerage 20 | STT 37.00 | NSE 4.54 | SEBI 0.15 | GST 4.44 -> 66.13; slippage 0.74 x 100
    assert at["exit_charges"] == 66.13 and at["exit_slippage"] == 74.0 and at["pnl_at_stop"] == -2165.13
    assert daily_budget.leg_at_stop({**eq, "product": None}, COSTS)["pnl_at_stop"] is None


def test_day_facts_with_two_futures_and_a_closed_leg_returns_used_open_risk_and_realised_net():
    closed = {"status": "CLOSED", "name": "PE", "realised_gross": 2400.0, "charges": 67.02}
    bank = {**FUT, "name": "BANKNIFTY JAN FUT", "tradingsymbol": "BANKNIFTY27JANFUT", "open_quantity": 30,
            "avg_entry": 60000.0, "current_stop": 59000.0, "entry_charges": 30.0}
    d = daily_budget.day_facts([closed, FUT, bank], COSTS)
    assert d["realised_net"] == 2332.98
    assert d["open_risk"] is not None and d["open_risk"] > 46000
    assert d["used"] == round(d["open_risk"] - 2332.98, 2)
    assert d["unavailable"] == {}


def test_an_open_leg_with_unknown_risk_no_longer_hides_the_realised_net():
    closed = {"status": "CLOSED", "name": "PE", "realised_gross": 2400.0, "charges": 67.02}
    d = daily_budget.day_facts([closed, {**FUT, "current_stop": None}], COSTS)
    assert d["realised_net"] == 2332.98
    assert d["used"] is None and "no stop set" in d["unavailable"]["used"]


def test_a_missing_futures_rate_is_unknown_never_zero():
    no_stt = {**COSTS, "futures": {k: v for k, v in COSTS["futures"].items() if k != "stt_sell_pct"}}
    assert option_charges.tariff_charges("FUTURE", "NRML", 0.0, 1860000.0, [1860000.0], no_stt) is None
    ch = fills_basis.charges("FUTURE", "NRML", 1800000.0, 1860000.0, [1800000.0, 1860000.0], no_stt, exchange="NFO")
    assert ch["total"] is None                               # the old copy charged 0 STT here
    # a buy-only order does not need the sell-side STT rate
    assert option_charges.tariff_charges("FUTURE", "NRML", 1860000.0, 0.0, [1860000.0], no_stt) is not None


def test_a_future_on_an_unknown_exchange_is_not_priced_at_the_nse_rate():
    assert option_charges.tariff_charges("FUTURE", "NRML", 0.0, 100000.0, [100000.0], COSTS, "MCX", "CRUDEOIL") is None
    bse = option_charges.tariff_charges("FUTURE", "NRML", 0.0, 100000.0, [100000.0], COSTS, "BFO", "SENSEX27JANFUT")
    assert bse["segment"] == "BSE_FO_FUTURES" and bse["exchange"] == 0.0
