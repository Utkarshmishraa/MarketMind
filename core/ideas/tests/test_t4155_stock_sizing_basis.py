"""T-4155 (19 Nov 2026): a stock idea held over several sessions (horizon FLASH, 0-10 days, or SHORT_TERM, 1-3 months: both
carried over the close, ideas.lifecycle.MULTI_DAY_HORIZONS) was sized with the INTRADAY (MIS) charge rates, so its 'charges per
share' left out the delivery securities transaction tax on both sides and the delivery stamp duty. Its facts now use the
delivery (CNC) block of config/costs.yaml (verified 9 Oct 2026, https://zerodha.com/charges), the basis the backtest takes for a
trade that exits on a later day. An intraday idea and a card with no horizon keep the intraday block. Fixed values; no network."""
from __future__ import annotations

from ideas import risk_budget as rb

CARD = {"kind": "EQUITY", "entry": 1000.0, "stop": 990.0, "side": "BUY"}
BUDGET = {"live_cash": 50000.0}


def _facts(horizon):
    return rb.item_sizing(BUDGET, {}, {**CARD, "horizon": horizon})["entry_facts"]


def test_a_multi_session_stock_idea_is_charged_on_the_delivery_basis():
    intraday, flash, short = _facts("INTRADAY"), _facts("FLASH"), _facts("SHORT_TERM")
    assert intraday["charges_basis"] == "round trip, entry to stop, intraday (MIS) basis (config/costs.yaml)"
    assert flash["charges_basis"] == short["charges_basis"] == "round trip, entry to stop, delivery (CNC) basis (config/costs.yaml)"
    assert flash["charges_per_lot"] == short["charges_per_lot"] > intraday["charges_per_lot"]   # old: the intraday figure
    # delivery: 0.1 % STT on the buy and on the sell, 0.015 % stamp on the buy, DP charge on the sell, no brokerage
    assert flash["charges_per_lot"] > 2.0 > intraday["charges_per_lot"]
    assert flash["worst_case_per_lot"] > intraday["worst_case_per_lot"] > 1000.0
    assert flash["unknown"] == {} and flash["information_only"] is True   # facts only, never a size


def test_no_horizon_or_an_intraday_horizon_keeps_the_intraday_basis():
    assert _facts(None)["charges_per_lot"] == _facts("INTRADAY")["charges_per_lot"] == _facts("")["charges_per_lot"]
    assert _facts("flash")["charges_basis"].find("delivery") > 0   # the horizon word is not case sensitive


def test_a_missing_delivery_rate_is_unknown_not_zero():
    costs = rb.load_costs()
    gap = {**costs, "equity_delivery": {k: v for k, v in costs["equity_delivery"].items() if k != "stt_sell_pct"}}
    bare = rb.item_sizing(BUDGET, {}, {**CARD, "horizon": "FLASH"}, costs=gap)["entry_facts"]
    assert "equity charges unknown (config/costs.yaml equity_delivery misses a rate)" in bare["text"]
