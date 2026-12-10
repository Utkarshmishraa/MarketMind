"""T-4309 item 3 (live review 20 Nov 2026): Portfolio risk said 'Worst case driven most by NIFTY NOV 25400 CE' while the
Trades list says 'NIFTY Nov 25400 Call'. One contract name style: the python short_contract mirrors the web's
shortContract, and the stress line uses it."""
from __future__ import annotations

from shared.contracts.kite_names import short_contract
from trades import portfolio_risk as pr
from trades import portfolio_stress as ps


def test_short_contract_says_options_and_futures_in_the_trades_list_style():
    assert short_contract("NIFTY NOV 25400 CE") == "NIFTY Nov 25400 Call"
    assert short_contract("BANKNIFTY DEC 62700 PE") == "Bank NIFTY Dec 62700 Put"   # T-4261: the index name
    assert short_contract("NIFTY 17th w NOV 25200 CE") == "NIFTY 17 Nov 25200 Call"
    assert short_contract("NIFTY JAN FUT") == "NIFTY Jan future"
    assert short_contract("RELIANCE") == "RELIANCE" and short_contract(None) == ""


def test_the_worst_case_line_names_the_leg_in_the_plain_style():
    view = {"stress": {"worst": {"change": -50000.0}},
            "drivers": [{"name": "NIFTY NOV 25400 CE", "change": -30000.0}]}
    texts = [x["text"] for x in ps.lines(view)]
    assert texts and texts[0].startswith("Worst case driven most by NIFTY Nov 25400 Call (")
    assert "NIFTY NOV 25400 CE" not in texts[0]


def test_a_position_without_a_display_name_gets_the_kite_display_name_not_the_raw_symbol():
    named = pr.name_of({"tradingsymbol": "BANKNIFTY26DEC62700CE"})
    assert named == "Bank NIFTY Dec 62700 Call" and short_contract(named) == named   # the one style, already
    assert pr.name_of({"display_name": "NIFTY NOV 25400 CE", "tradingsymbol": "x"}) == "NIFTY Nov 25400 Call"   # T-4309: one style
    assert pr.name_of({"id": "7"}) == "7"


def test_every_name_the_portfolio_risk_read_carries_is_in_the_one_style():
    """Live 21 Nov 2026: the drivers list, the strategy labels and the hedge sentence still read 'INDHOTEL DEC 950 CE' and
    'long NIFTY JAN FUT protected by NIFTY JAN 25000 PE' (the web prints them as they come)."""
    from trades import hedges
    assert pr.name_of({"id": "1", "display_name": "INDHOTEL DEC 950 CE", "tradingsymbol": "INDHOTEL26DEC950CE"}) == "INDHOTEL Dec 950 Call"
    assert pr.name_of({"id": "2", "display_name": "NIFTY JAN FUT", "tradingsymbol": "NIFTY26JANFUT"}) == "NIFTY Jan future"
    assert hedges._name({"name": "NIFTY JAN 25000 PE"}) == "NIFTY Jan 25000 Put"
