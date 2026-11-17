"""T-1114: held contracts absent from the option-chain window still use their cached-catalogue tick token."""
from __future__ import annotations

from ideas.ideas import monitor_positions


def test_held_option_without_tracker_token_resolves_exact_catalogue_contract():
    held = {"tradingsymbol": "NIFTY26OCT23200PE", "kind": "OPTION", "lot_size": None}
    catalogue = [{"tradingsymbol": "NIFTY26OCT23200PE", "instrument_token": 987654,
                  "lot_size": 75, "strike": 23200.0, "instrument_type": "PE"}]

    resolved = monitor_positions._position_quote_contract(held, catalogue)

    assert resolved == {"instrument_token": 987654, "lot_size": 75, "strike": 23200.0, "option_type": "PE"}
    assert monitor_positions._position_quote_contract(held, []) == {}
