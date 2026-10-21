"""T-1256: an option contract's exchange comes from the Kite instrument master (BFO for SENSEX/BANKEX, NFO for NSE
index and stock options), and the charges then use the BSE F&O rate from config/costs.yaml ``bse_fo``.

Primary source: Kite public instrument list https://api.kite.trade/instruments/BFO (read 22 Oct 2026), e.g.
``287785477,1124162,SENSEX26O2273900CE,"SENSEX",0,2026-10-22,73900,0.05,20,CE,BFO-OPT,BFO``."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml

import option_charges
from orchestrator.ideas.options import Contract
from orchestrator.ideas.simulate import contract_payload
from orchestrator.watch_market import parse_instruments

COSTS = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "costs.yaml").read_text(encoding="utf-8"))
HEADER = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size," \
         "instrument_type,segment,exchange\n"
ROWS = (
    '287785477,1124162,SENSEX26O2273900CE,"SENSEX",0,2026-10-22,73900,0.05,20,CE,BFO-OPT,BFO\n'
    '287785478,1124163,BANKEX26OCT62000PE,"BANKEX",0,2026-10-29,62000,0.05,30,PE,BFO-OPT,BFO\n'
    '12345678,48233,NIFTY26O2224800CE,"NIFTY",0,2026-10-22,24800,0.05,75,CE,NFO-OPT,NFO\n'
)


def _contracts():
    rows = parse_instruments(HEADER + ROWS, date(2026, 10, 21))
    return {r["underlying"]: Contract(r["symbol"], r["instrument_token"], r["underlying"],
                                      date.fromisoformat(r["expiry"]), r["strike"], r["option_type"],
                                      r["lot_size"], r.get("tick_size"), r["exchange"]) for r in rows}


def test_instrument_master_keeps_bfo_options_with_their_exchange():
    rows = {r["symbol"]: r for r in parse_instruments(HEADER + ROWS, date(2026, 10, 21))}
    assert rows["SENSEX26O2273900CE"]["exchange"] == "BFO"
    assert rows["SENSEX26O2273900CE"]["option_type"] == "CE" and rows["SENSEX26O2273900CE"]["strike"] == 73900
    assert rows["BANKEX26OCT62000PE"]["exchange"] == "BFO"
    assert rows["NIFTY26O2224800CE"]["exchange"] == "NFO"


def test_contract_payload_says_bfo_for_sensex_bankex_and_nfo_for_nifty():
    contracts = _contracts()
    assert contract_payload(contracts["SENSEX"])["exchange"] == "BFO"
    assert contract_payload(contracts["BANKEX"])["exchange"] == "BFO"
    assert contract_payload(contracts["NIFTY"])["exchange"] == "NFO"


def test_contract_without_master_exchange_takes_the_underlyings_fo_exchange():
    sensex = Contract("SENSEX26O2273900CE", 1, "SENSEX", date(2026, 10, 22), 73900.0, "CE", 20)
    nifty = Contract("NIFTY26O2224800CE", 2, "NIFTY", date(2026, 10, 22), 24800.0, "CE", 75)
    stock = Contract("RELIANCE26OCT3000CE", 3, "RELIANCE", date(2026, 10, 27), 3000.0, "CE", 500)
    assert contract_payload(sensex)["exchange"] == "BFO"
    assert contract_payload(nifty)["exchange"] == "NFO"
    assert contract_payload(stock)["exchange"] == "NFO"


def test_payload_exchange_charges_sensex_at_the_bse_rate_and_nifty_at_the_nse_rate():
    contracts = _contracts()
    sensex, nifty = contract_payload(contracts["SENSEX"]), contract_payload(contracts["NIFTY"])
    bse = COSTS["bse_fo"]["sensex_bankex_options_txn_pct_of_premium"]
    nse = COSTS["exchange"]["nse_txn_pct_of_premium"]
    assert bse != nse
    # a caller that trusts the payload's exchange (risk budget, idea sizing) gets the BSE F&O rate for SENSEX
    assert option_charges.txn_pct(COSTS, sensex["exchange"], sensex["tradingsymbol"]) == bse
    assert option_charges.txn_pct(COSTS, nifty["exchange"], nifty["tradingsymbol"]) == nse
    by_symbol = option_charges.round_trip(200.0, 260.0, 20, COSTS, None, sensex["tradingsymbol"])
    assert option_charges.round_trip(200.0, 260.0, 20, COSTS, sensex["exchange"], sensex["tradingsymbol"]) == by_symbol
