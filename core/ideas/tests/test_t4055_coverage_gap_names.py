"""T-4055 (System › Settings, Collector and coverage, live 19 Nov 2026): a coverage gap said 'NIFTYNXT50 23 Nov options: 444
contracts not watched' (the exchange root) while Ideas and the Option chain say 'NIFTY Next 50'. A gap names its index by the
plain name; a stock keeps its symbol. SIMULATED coverage record; fails on the old code."""
from __future__ import annotations

from ideas.system_view import strategies


def test_a_gap_names_an_index_by_its_plain_name_and_a_stock_by_its_symbol():
    nxt = strategies.gap_row({"underlying": "NIFTYNXT50", "expiry": "2026-11-23", "kind": "OPT", "not_subscribed": 444}, True)
    assert nxt == {"label": "NIFTY Next 50 23 Nov options", "text": "NIFTY Next 50 23 Nov options: 444 not watched (rotating)", "count": 444}
    sensex = strategies.gap_row({"underlying": "SENSEX", "expiry": "2026-12-31", "kind": "OPT", "not_subscribed": 466}, False)
    assert sensex["label"] == "SENSEX 31 Dec options"
    assert strategies.gap_row({"underlying": "RELIANCE", "expiry": "2026-11-24", "kind": "FUT", "not_subscribed": 1}, False)["label"] == "RELIANCE 24 Nov futures"
    assert strategies.gap_row({"underlying": "MIDCPNIFTY", "expiry": "2026-11-24", "kind": "OPT", "not_subscribed": 5}, False)["label"] == "Midcap NIFTY 24 Nov options"
