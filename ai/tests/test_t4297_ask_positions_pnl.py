"""T-4297 (live review 20 Nov 2026): 'how are my open positions' gave entry, stop and targets but no profit or loss. The
MarketMind-written sentences lead with the total and give each position's open P&L, the Trades page's figures. SIMULATED rows."""
from __future__ import annotations

from aiad.intelligence import ask_own

POSITIONS = {"available": True, "pnl_total": 2343.0 - 182.0, "rows": [
    {"name": "NIFTY 17th w NOV 25400 CE", "symbol": "N1", "entry": 100.0, "now": {"price": 150.2}, "pnl": 2343.0, "stop": 125.25},
    {"name": "BAJAJFINSV DEC 1880 CE", "symbol": "B1", "entry": 50.0, "now": {"price": 48.0}, "pnl": -182.0, "stop": 40.0}]}


def test_the_template_leads_with_the_total_and_names_each_positions_pnl():
    out = ask_own.template_sentences({"positions": POSITIONS})
    assert out[0] == "Your open positions are Rs 2,161.00 in total (open P&L)."
    assert "open P&L Rs 2,343.00" in out[1]
    assert "open P&L -Rs 182.00" in out[2]


def test_no_total_sentence_when_the_total_is_not_served():
    part = {k: v for k, v in POSITIONS.items() if k != "pnl_total"}
    assert not any("in total" in s for s in ask_own.template_sentences({"positions": part}))
