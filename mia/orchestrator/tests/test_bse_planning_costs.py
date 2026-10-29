"""T-295 follow-up (9 Oct 2026): planning figures (risk_budget, option_guide, daily_budget) take the BSE (BFO)
exchange transaction charge for SENSEX/BANKEX/BSE contracts, chosen by the same helper as trade_tracker fills_basis;
an unknown exchange is UNAVAILABLE, never the NSE rate. Rates: config/costs.yaml (BSE notice 20240927-37, NSE circular
NSE/FA/73061). Synthetic prices only."""
import yaml

import option_charges
from orchestrator import risk_budget
from market_contracts import option_facts
from market_contracts import risk_config
from market_contracts import daily_budget
from orchestrator.risk_budget import COSTS_PATH

COSTS = yaml.safe_load(COSTS_PATH.read_text(encoding="utf-8"))
NSE = COSTS["exchange"]["nse_txn_pct_of_premium"]
BSE = COSTS["bse_fo"]["sensex_bankex_options_txn_pct_of_premium"]
BSE_OTHER = COSTS["bse_fo"]["other_options_txn_pct_of_premium"]


def test_selection_by_exchange_and_symbol():
    def pick(costs, exchange, symbol):
        return option_charges.txn_pct(costs, exchange, symbol, "OPTION")
    assert NSE != BSE
    assert pick(COSTS, "NFO", "NIFTY26OCT25000CE") == NSE
    assert pick(COSTS, None, "NIFTY") == NSE                       # no exchange, NSE symbol: unchanged
    assert pick(COSTS, "BFO", "SENSEX26OCT82000CE") == BSE
    assert pick(COSTS, None, "SENSEX") == BSE and pick(COSTS, None, "BANKEX") == BSE
    assert pick(COSTS, "BFO", "SENSEX5026OCT1000CE") == BSE_OTHER  # SENSEX 50 / stock options: the other BSE rate
    assert pick(COSTS, "BFO", "RELIANCE26OCT1400CE") == BSE_OTHER
    assert pick(COSTS, "MCX", "CRUDEOIL") is None                   # unknown exchange: UNAVAILABLE
    no_bse = {k: v for k, v in COSTS.items() if k != "bse_fo"}
    assert pick(no_bse, "BFO", "SENSEX26OCT82000CE") is None        # no BSE rate: never the NSE rate
    assert pick(no_bse, None, "SENSEX") is None


def _exch_part(fn, *args, **kw):
    """The exchange part of a charge = charge(rate) - charge(rate 0), with GST on it."""
    zero = dict(COSTS, exchange=dict(COSTS["exchange"], nse_txn_pct_of_premium=0.0),
                bse_fo=dict(COSTS["bse_fo"], sensex_bankex_options_txn_pct_of_premium=0.0))
    return fn(*args, COSTS, **kw) - fn(*args, zero, **kw)


def test_risk_budget_round_trip_and_buy_charges_use_the_bse_rate():
    gst = 1 + COSTS["gst"]["pct"] / 100
    turnover = (200 + 100) * 20
    nse = _exch_part(risk_budget.round_trip_costs, 200.0, 100.0, 20)
    bse = _exch_part(risk_budget.round_trip_costs, 200.0, 100.0, 20, exchange="BFO", symbol="SENSEX26OCT82000CE")
    assert abs(nse - turnover * NSE / 100 * gst) < 0.02 and abs(bse - turnover * BSE / 100 * gst) < 0.02
    assert risk_budget.round_trip_costs(200.0, 100.0, 20, COSTS, exchange="MCX") is None
    assert risk_budget.buy_charges(200.0, 20, COSTS, "BFO", "SENSEX26OCT82000CE") < risk_budget.buy_charges(
        200.0, 20, COSTS, "NFO", "NIFTY26OCT25000CE")


def test_item_sizing_passes_the_contract_exchange():
    budget = {"one_r": 5000.0, "confirmed": True, "live_cash": 100000.0}
    cfg = risk_config.load_config()

    def sizing(contract):
        return risk_budget.item_sizing(budget, cfg, {"kind": "OPTION", "side": "BUY", "entry": 200.0, "stop": 150.0,
                                                     "targets": [260.0], "contract": contract})

    nfo = sizing({"lot_size": 20, "exchange": "NFO", "tradingsymbol": "NIFTY26OCT25000CE"})
    bfo = sizing({"lot_size": 20, "exchange": "BFO", "tradingsymbol": "SENSEX26OCT82000CE"})
    unknown = sizing({"lot_size": 20, "exchange": "MCX", "tradingsymbol": "CRUDEOIL26OCT6000CE"})
    assert bfo["costs_per_lot"] < nfo["costs_per_lot"]
    expected = risk_budget.round_trip_costs(200.0, 150.0, 20, COSTS, "BFO", "SENSEX26OCT82000CE")
    assert bfo["costs_per_lot"] == expected
    assert unknown["costs_per_lot"] is None and "costs" in unknown["unavailable"]


def test_option_guide_round_trip_uses_the_bse_rate_for_sensex():
    nse = option_facts.round_trip_costs(200.0, 100.0, 20, COSTS, symbol="NIFTY")
    bse = option_facts.round_trip_costs(200.0, 100.0, 20, COSTS, symbol="SENSEX")
    gst = 1 + COSTS["gst"]["pct"] / 100
    assert abs((nse - bse) - 6000 * (NSE - BSE) / 100 * gst) < 0.011   # T-955: parts rounded to paise
    assert option_facts.round_trip_costs(200.0, 100.0, 20, COSTS, exchange="MCX") is None
    assert option_facts.round_trip_costs(200.0, 100.0, 20, COSTS) == nse   # default (no symbol) unchanged


def test_daily_budget_exit_at_stop_uses_the_leg_exchange():
    leg = {"name": "x", "kind": "OPTION", "side": "BUY", "avg_entry": 200.0, "open_quantity": 20,
           "current_stop": 150.0, "entry_charges": 30.0}
    nfo = daily_budget.leg_at_stop({**leg, "exchange": "NFO", "tradingsymbol": "NIFTY26OCT25000CE"}, COSTS)
    bfo = daily_budget.leg_at_stop({**leg, "exchange": "BFO", "tradingsymbol": "SENSEX26OCT82000CE"}, COSTS)
    unknown = daily_budget.leg_at_stop({**leg, "exchange": "MCX", "tradingsymbol": "CRUDEOIL"}, COSTS)
    assert bfo["exit_charges"] < nfo["exit_charges"]
    assert bfo["exit_charges"] == daily_budget.side_charges(150.0, 20, COSTS, "SELL", "BFO", "SENSEX26OCT82000CE")
    assert unknown["exit_charges"] is None and unknown["pnl_at_stop"] is None and unknown["reason"]
