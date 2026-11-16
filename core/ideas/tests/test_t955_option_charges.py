"""T-955 (audit T-912 row 2): option charges come from ONE formula, core/option_charges.py.

Before T-955 option_charges.costs_for (paper ledger, session outcomes, backtests) always charged the NSE fee and
read a missing rate as 0, while the Orchestrator planning copies used the BSE fee for SENSEX/BFO and returned None.
Rates: config/costs.yaml (NSE circular NSE/FA/73061, BSE notice 20240927-37, NSE/FATAX/73524, NSE stamp page, SEBI
Schedule III, zerodha.com/charges). Synthetic prices only; no Kite, no orders."""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest

import option_charges
from ideas import paper_ledger, risk_budget, session_outcomes
from shared.contracts import option_facts
from shared.contracts import daily_budget
from option_charges import costs_for
from option_charges import load_costs
from trades import fills_basis

CORE = Path(__file__).resolve().parents[2]
COSTS = load_costs()
SENSEX = "SENSEX26OCT82000CE"
NIFTY = "NIFTY26OCT25000CE"


def _expected(buy: float, sell: float, orders: int, txn_pct: float) -> float:
    """Independent contract-note arithmetic from the costs.yaml rates (each part to paise, total = sum of parts)."""
    c = COSTS
    turnover = buy + sell
    brokerage = c["brokerage"]["per_executed_order_rupees"] * orders
    exch = turnover * txn_pct / 100
    ipft = turnover * c["exchange"]["ipft_rupees_per_crore"] / 1e7
    sebi = turnover * c["sebi"]["turnover_fee_rupees_per_crore"] / 1e7
    parts = [brokerage, sell * c["stt"]["sell_side_pct_of_premium"] / 100, exch, ipft, sebi,
             buy * c["stamp_duty"]["buy_side_pct"] / 100, (brokerage + exch + sebi + ipft) * c["gst"]["pct"] / 100]
    return round(sum(round(p, 2) for p in parts), 2)


NSE_PCT = COSTS["exchange"]["nse_txn_pct_of_premium"]
BSE_PCT = COSTS["bse_fo"]["sensex_bankex_options_txn_pct_of_premium"]
BSE_OTHER = COSTS["bse_fo"]["other_options_txn_pct_of_premium"]


@pytest.mark.parametrize("exchange,symbol,pct", [
    ("NFO", NIFTY, NSE_PCT), (None, "NIFTY", NSE_PCT), (None, "BANKNIFTY", NSE_PCT),
    ("BFO", SENSEX, BSE_PCT), (None, SENSEX, BSE_PCT), (None, "BANKEX", BSE_PCT),
    ("BFO", "SENSEX5026OCT1000CE", BSE_OTHER), ("BFO", "RELIANCE26OCT1400CE", BSE_OTHER)])
def test_parity_table_nse_vs_bse(exchange, symbol, pct):
    entry, exit_, qty = 212.35, 97.4, 75
    want = _expected(entry * qty, exit_ * qty, 2, pct)
    assert option_charges.round_trip(entry, exit_, qty, COSTS, exchange, symbol) == want
    assert risk_budget.round_trip_costs(entry, exit_, qty, COSTS, exchange, symbol) == want
    assert option_facts.round_trip_costs(entry, exit_, qty, COSTS, exchange, symbol) == want
    assert costs_for(entry, exit_, qty, 1, COSTS, exchange=exchange, symbol=symbol)["statutory_and_broker"] == want
    leg = fills_basis.charges("OPTION", "NRML", entry * qty, exit_ * qty, [entry * qty, exit_ * qty], COSTS,
                              exchange=exchange or ("BFO" if symbol.startswith(("SENSEX", "BANKEX")) else "NFO"),
                              tradingsymbol=symbol)
    assert leg["total"] == want
    assert daily_budget.side_charges(entry, qty, COSTS, "BUY", exchange, symbol) == _expected(entry * qty, 0, 1, pct)
    assert daily_budget.side_charges(exit_, qty, COSTS, "SELL", exchange, symbol) == _expected(0, exit_ * qty, 1, pct)


def test_bse_fee_is_not_the_nse_fee():
    assert BSE_PCT != NSE_PCT
    nse = option_charges.round_trip(200.0, 100.0, 20, COSTS, "NFO", NIFTY)
    bse = option_charges.round_trip(200.0, 100.0, 20, COSTS, "BFO", SENSEX)
    assert bse < nse


def test_a_sensex_trade_is_charged_the_same_everywhere():
    """Paper ledger, session outcomes, risk budget and option guide give one figure for one SENSEX trade
    (before T-955 the paper ledger and session outcomes used the NSE fee)."""
    entry, exit_, lot = 180.0, 240.0, 20
    planning = risk_budget.round_trip_costs(entry, exit_, lot, COSTS, symbol=SENSEX)
    assert planning == option_facts.round_trip_costs(entry, exit_, lot, COSTS, symbol=SENSEX)
    from option_charges import costs_on_base
    old_basis = costs_on_base(COSTS, None)   # the session below is before the first paper cost base: its stored 0.5 %
    labelled = costs_for(entry, exit_, lot, 1, old_basis, symbol=SENSEX)
    assert labelled["statutory_and_broker"] == planning and labelled["venue"] == "BSE"
    money = session_outcomes._rupees("OPTION", entry, exit_, "BUY", lot, COSTS, SENSEX)
    assert money["costs_rupees_1_lot"] == labelled["total"]
    row = {"idea_id": "S", "side": "BUY", "entry": entry, "stop": 150.0, "targets": [exit_], "levels_valid": True,
           "outcome": "T1_BEFORE_STOP", "exit_type": "T1_HIT", "exit_price": exit_, "kind": "OPTION", "lot_size": lot,
           "exit_fill": {"price": exit_, "basis": "CANDLE", "label": None},
           "provenance": "LIVE", "gates": {}, "rule_version": "v@1", "symbol": "SENSEX", "tradingsymbol": SENSEX}
    paper = paper_ledger.paper_row(row, "2026-10-16", COSTS, None)
    assert paper["costs_rupees_1_lot"] == labelled["total"]
    nse_total = costs_for(entry, exit_, lot, 1, old_basis, symbol=NIFTY)["total"]
    assert paper["costs_rupees_1_lot"] < nse_total                       # the BSE fee, not the NSE fee


@pytest.mark.parametrize("block,key", [("exchange", "nse_txn_pct_of_premium"), ("stt", "sell_side_pct_of_premium"),
                                       ("stamp_duty", "buy_side_pct"), ("sebi", "turnover_fee_rupees_per_crore"),
                                       ("gst", "pct"), ("brokerage", "per_executed_order_rupees")])
def test_a_missing_rate_is_unavailable_never_zero(block, key):
    broken = copy.deepcopy(COSTS)
    del broken[block][key]
    assert option_charges.round_trip(200.0, 100.0, 20, broken, "NFO", NIFTY) is None
    assert risk_budget.round_trip_costs(200.0, 100.0, 20, broken, "NFO", NIFTY) is None
    assert option_facts.round_trip_costs(200.0, 100.0, 20, broken, "NFO", NIFTY) is None
    side = "SELL" if block == "stt" else "BUY"                 # a side needs only its own statutory rate
    assert daily_budget.side_charges(200.0, 20, broken, side, "NFO", NIFTY) is None
    out = costs_for(200.0, 100.0, 20, 1, broken, symbol=NIFTY)
    assert out["total"] is None and out["statutory_and_broker"] is None
    assert session_outcomes._rupees("OPTION", 200.0, 100.0, "BUY", 20, broken, NIFTY)["costs_rupees_1_lot"] is None
    assert fills_basis.charges("OPTION", "NRML", 4000.0, 2000.0, [4000.0, 2000.0], broken, exchange="NFO",
                               tradingsymbol=NIFTY)["total"] is None


def test_a_missing_bse_rate_never_borrows_the_nse_rate():
    broken = copy.deepcopy(COSTS)
    del broken["bse_fo"]["sensex_bankex_options_txn_pct_of_premium"]
    assert option_charges.round_trip(200.0, 100.0, 20, broken, "BFO", SENSEX) is None
    assert costs_for(200.0, 100.0, 20, 1, broken, symbol=SENSEX)["total"] is None
    assert fills_basis.charges("OPTION", "NRML", 4000.0, 2000.0, [4000.0, 2000.0], broken, exchange="BFO",
                               tradingsymbol=SENSEX)["total"] is None
    assert option_charges.round_trip(200.0, 100.0, 20, COSTS, "MCX", "CRUDEOIL26OCT6000CE") is None


def test_a_buy_order_does_not_need_the_sell_side_stt_rate():
    broken = copy.deepcopy(COSTS)
    del broken["stt"]["sell_side_pct_of_premium"]
    assert daily_budget.side_charges(200.0, 20, broken, "BUY", "NFO", NIFTY) ==         daily_budget.side_charges(200.0, 20, COSTS, "BUY", "NFO", NIFTY)


def test_one_rounding_rule_breakdown_adds_up():
    out = option_charges.charges(212.35 * 75, 97.4 * 75, COSTS, 2, "BFO", SENSEX)
    assert out["total"] == round(sum(out[k] for k in option_charges.PARTS), 2)
    assert all(out[k] == round(out[k], 2) for k in option_charges.PARTS)


def test_gst_applies_to_exactly_the_heading_9971_services():
    """T-3621 (CBIC 11/2017-CT(Rate) serial 15 Heading 9971 item (vii), 18 %): GST on brokerage, exchange charge, SEBI
    fee and IPFT only; STT and stamp duty are taxes, never in the base. A bigger STT or stamp leaves GST unchanged."""
    assert COSTS["gst"]["pct"] == 18
    assert set(COSTS["gst"]["applies_to"]) == {"brokerage", "exchange", "sebi", "ipft"}
    out = option_charges.charges(150.0 * 75, 180.0 * 75, COSTS, 2, "NFO", NIFTY)
    heavy = copy.deepcopy(COSTS)
    heavy["stt"]["sell_side_pct_of_premium"] *= 10
    heavy["stamp_duty"]["buy_side_pct"] *= 10
    taxed = option_charges.charges(150.0 * 75, 180.0 * 75, heavy, 2, "NFO", NIFTY)
    assert taxed["stt"] > out["stt"] and taxed["stamp_duty"] > out["stamp_duty"]
    assert taxed["gst"] == out["gst"] > 0
    base = 2 * COSTS["brokerage"]["per_executed_order_rupees"] + 330.0 * 75 * (
        out["txn_pct"] / 100 + (COSTS["exchange"]["ipft_rupees_per_crore"]
                                + COSTS["sebi"]["turnover_fee_rupees_per_crore"]) / 1e7)
    assert out["gst"] == round(base * 0.18, 2)
    for kind, product in (("FUTURE", None), ("EQUITY", "MIS"), ("EQUITY", "CNC")):
        block = option_charges.tariff_block(kind, product)
        assert COSTS[block]["gst_pct"] == 18
        plain = option_charges.tariff_charges(kind, product, 100000.0, 101000.0, [100000.0, 101000.0], COSTS, "NFO")
        heavier = copy.deepcopy(COSTS)
        heavier[block]["stt_sell_pct"] *= 10
        heavier[block]["stamp_buy_pct"] *= 10
        more = option_charges.tariff_charges(kind, product, 100000.0, 101000.0, [100000.0, 101000.0], heavier, "NFO")
        assert more["gst"] == plain["gst"], block
        base = plain["brokerage"] + plain["exchange"] + plain["sebi"] + plain["ipft"]   # rounded parts: within paise
        assert abs(plain["gst"] - base * 0.18) < 0.01, block


RATE_KEYS = re.compile(r"sell_side_pct_of_premium|nse_txn_pct_of_premium|buy_side_pct|turnover_fee_rupees_per_crore|"
                       r"options_txn_pct_of_premium|per_executed_order_rupees|futures_txn_pct|[\"']bse_fo[\"']")


def test_guard_no_other_module_computes_option_charges():
    """Only core/option_charges.py reads the option charge rates (tests and costs.yaml excepted)."""
    offenders = []
    for path in CORE.rglob("*.py"):
        rel = path.relative_to(CORE).as_posix()
        if "/tests/" in f"/{rel}" or rel == "option_charges.py" or "node_modules" in rel or ".venv" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if RATE_KEYS.search(text):
            offenders.append(rel)
    assert offenders == [], f"option charge maths outside option_charges.py: {offenders}"


def test_option_charges_is_standalone():
    text = (CORE / "option_charges.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+(ideas|backtest|trades|collector|src)\b", text, re.M)


def test_costs_yaml_has_one_reader_in_the_shared_module():
    """T-1250: load_costs and costs_for live in option_charges (shared), so the Tracker and ideas read costs.yaml without importing
    the research package; old code: backtest.outcomes.load_costs / costs_for and five import-boundary exceptions."""
    from backtest import outcomes
    assert not hasattr(outcomes, "load_costs") and outcomes.costs_for is option_charges.costs_for   # one home
    assert COSTS["config_version"] and "brokerage" in COSTS
    for rel in ("trades/personal_trades.py", "trades/console_compare.py", "ideas/session_outcomes_inputs.py",
                "ideas/paper_ledger.py", "ideas/session_outcomes.py"):
        text = (CORE / rel).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+backtest\b", text, re.M), rel


def test_every_costs_yaml_read_goes_through_option_charges(monkeypatch):
    """New ticket after T-1250 (lead 1 Nov): collector/validation.py, ideas/risk_budget.py and the option facts each
    parsed costs.yaml themselves (old code: three more readers). Now every one calls option_charges.load_costs: a reader
    that bypasses it never sees the stubbed answer below, and no other source names costs.yaml as a path to open."""
    from collector import validation
    from shared.contracts import option_facts as facts
    marker = {"config_version": "stub", "brokerage": {}}
    monkeypatch.setattr(option_charges, "load_costs", lambda path=None: dict(marker))
    assert risk_budget.load_costs() == marker and facts.load_config()["costs"] == marker
    assert not hasattr(validation, "load_costs")
    readers = [p.relative_to(CORE).as_posix() for p in CORE.rglob("*.py")
               if "tests" not in p.parts and "node_modules" not in p.parts
               and re.search(r"""(/|_yaml\()\s*["']costs\.yaml["']""", p.read_text(encoding="utf-8"))]
    assert readers == ["option_charges.py"], readers
