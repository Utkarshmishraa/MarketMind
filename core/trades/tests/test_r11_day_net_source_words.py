"""The day net's `source` line is shown as it is in the Trades drawer: plain words, no "Tracker" service name and no
ticket id (R11 plain words, owner 17 Oct). Fails on the old text "Trade Tracker: your Kite fills (FIFO legs) ..."."""
import re

from trades import fills_basis


def test_day_net_source_is_plain_words():
    net = fills_basis.day_net([{"name": "NIFTY CE", "status": "CLOSED", "gross_since_entry": 120.0, "realised_today": 120.0,
                                "unrealised_today": 0.0, "charges_today": 40.0}])
    assert net["value"] == 80.0
    source = net["source"]
    assert source.startswith("your trade record: your Kite fills")
    assert "Tracker" not in source and "FIFO" not in source
    assert not re.search(r"\b(T|R|D|AT|KT)-\d{2,4}\b", source)
    assert "estimate, not the broker contract note" in source
