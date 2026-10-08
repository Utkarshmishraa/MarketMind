"""T-295 (user APPROVED 8 Oct 2026): costs.yaml rates verified 9 Oct 2026 from primary sources (D-004), and a
hand calculation of one option round trip from those cited rates, checked against fills_basis.charges().

Rates used by the hand calculation (sources and dates are in the header of mia/config/costs.yaml):
  brokerage Rs 20 per executed order (zerodha.com/charges); STT 0.15 % of sell premium (Finance Act 2026, NSE
  NSE/FATAX/73524); NSE options Rs 3,553 per crore of premium each side incl. IPFT (NSE/FA/73061); BSE SENSEX options
  Rs 3,250 per crore (BSE notice 20240927-37); SEBI Rs 10 per crore; IPFT Rs 0.01 per crore (zerodha.com/charges);
  stamp 0.003 % of buy premium (NSE stamp duty page); GST 18 % on brokerage + exchange + SEBI + IPFT.

The 8 Oct risk second opinion (docs/reviews/2026-10/risk-second-opinion-2026-10-08.md) approximated charges as
"Rs 70 a lot"; it records no single leg's exact charges, so the sample below is a hand-built one-lot round trip.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from trade_tracker import fills_basis

COSTS = Path(__file__).resolve().parents[2] / "config" / "costs.yaml"


@pytest.fixture(scope="module")
def cfg() -> dict:
    return yaml.safe_load(COSTS.read_text(encoding="utf-8"))


def test_costs_yaml_carries_the_verified_rates(cfg):
    assert cfg["as_of"] == "2026-10-09"
    assert cfg["brokerage"]["per_executed_order_rupees"] == 20
    assert cfg["stt"] == {"sell_side_pct_of_premium": 0.15, "exercised_pct_of_intrinsic": 0.15}
    assert cfg["exchange"]["nse_txn_pct_of_premium"] == 0.03553
    assert cfg["sebi"]["turnover_fee_rupees_per_crore"] == 10 and cfg["stamp_duty"]["buy_side_pct"] == 0.003
    assert cfg["gst"]["pct"] == 18
    assert cfg["futures"]["stt_sell_pct"] == 0.05 and cfg["futures"]["nse_txn_pct"] == 0.00183
    assert cfg["futures"]["stamp_buy_pct"] == 0.002
    assert cfg["equity_intraday"]["stt_sell_pct"] == 0.025 and cfg["equity_intraday"]["stamp_buy_pct"] == 0.003
    assert cfg["equity_delivery"]["stt_buy_pct"] == 0.1 == cfg["equity_delivery"]["stt_sell_pct"]
    assert cfg["equity_delivery"]["stamp_buy_pct"] == 0.015 and cfg["equity_delivery"]["dp_rupees_per_sell"] == 15.34
    assert cfg["bse_fo"] == {"sensex_bankex_options_txn_pct_of_premium": 0.0325,
                             "other_options_txn_pct_of_premium": 0.005, "futures_txn_pct": 0.0}
    text = COSTS.read_text(encoding="utf-8")
    for cited in ("FA73061.pdf", "FATAX73524.pdf", "20240927-37", "zerodha.com/charges", "stockreg1.pdf",
                  "first-time-investor-stamp-duty-charges-taxes"):
        assert cited in text, cited
    assert "NOT re-fetched" not in text


def test_one_nifty_option_round_trip_matches_the_hand_calculation(cfg):
    # Buy 65 @ 200.00 (Rs 13,000), sell 65 @ 240.00 (Rs 15,600): one buy order + one sell order, NFO.
    # brokerage 2 x 20 = 40.00 | STT 15,600 x 0.15 % = 23.40 | exchange 28,600 x 0.03553 % = 10.16158 -> 10.16
    # SEBI 28,600 x 10 / 1e7 = 0.0286 -> 0.03 | IPFT 28,600 x 0.01 / 1e7 -> 0.00 | stamp 13,000 x 0.003 % = 0.39
    # GST 18 % x (40 + 10.16158 + 0.0286 + 0.0000286) = 9.03424 -> 9.03 | total = 83.01
    ch = fills_basis.charges("OPTION", "NRML", 13000.0, 15600.0, [13000.0, 15600.0], cfg,
                             exchange="NFO", tradingsymbol="NIFTY26OCT25000CE")
    assert ch["segment"] == "NSE_FO_OPTIONS"
    assert (ch["brokerage"], ch["stt"], ch["exchange"], ch["sebi"], ch["ipft"], ch["stamp_duty"], ch["gst"]) == \
        (40.0, 23.4, 10.16, 0.03, 0.0, 0.39, 9.03)
    assert ch["total"] == 83.01


def test_one_sensex_option_round_trip_uses_the_bse_charge(cfg):
    # Buy 20 @ 310.00 (Rs 6,200), sell 20 @ 350.00 (Rs 7,000), BFO. Exchange 13,200 x 0.0325 % = 4.29 (NSE rate
    # would give 4.69). STT 10.50 | SEBI 0.0132 -> 0.01 | stamp 6,200 x 0.003 % = 0.186 -> 0.19
    # GST 18 % x (40 + 4.29 + 0.0132 + 0.0000132) = 7.97458 -> 7.97 | total 40 + 10.50 + 4.29 + 0.01 + 0.19 + 7.97 = 62.96
    leg = {"realised": 800.0, "kind": "OPTION", "product": "NRML", "exchange": "BFO", "tradingsymbol": "SENSEX26O1682000CE",
           "buy_value": 6200.0, "sell_value": 7000.0, "order_values": [6200.0, 7000.0]}
    ch = fills_basis.leg_charges(leg, cfg)
    assert ch["segment"] == "BSE_FO_OPTIONS" and ch["exchange"] == 4.29 and ch["total"] == 62.96
    nse = fills_basis.leg_charges({**leg, "exchange": "NFO"}, cfg)
    assert nse["exchange"] == 4.69 and nse["segment"] == "NSE_FO_OPTIONS"


def test_bse_sensex50_options_and_bse_futures_rates(cfg):
    s50 = fills_basis.charges("OPTION", "NRML", 10000.0, 10000.0, [10000.0, 10000.0], cfg, exchange="BFO",
                              tradingsymbol="SENSEX5026OCT80000CE")
    assert s50["exchange"] == round(20000 * 0.005 / 100, 2)                  # Rs 500 per crore -> 1.00
    fut = fills_basis.charges("FUTURE", "NRML", 100000.0, 100000.0, [100000.0, 100000.0], cfg, exchange="BFO",
                              tradingsymbol="SENSEX26OCTFUT")
    assert fut["segment"] == "BSE_FO_FUTURES" and fut["exchange"] == 0.0     # BSE futures: NIL
    assert fut["stt"] == 50.0                                                 # 0.05 % of the sell value, as on NSE


def test_a_bfo_leg_without_a_bse_block_stays_unknown(cfg):
    no_bse = {k: v for k, v in cfg.items() if k != "bse_fo"}
    ch = fills_basis.charges("OPTION", "NRML", 100.0, 120.0, [100.0, 120.0], no_bse, exchange="BFO",
                             tradingsymbol="SENSEX26OCT82000CE")
    assert ch["total"] is None
