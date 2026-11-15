"""SENSEX in config/instruments.yaml (8 Oct 2026, RULES-VERIFICATION R-80..R-86).

The user trades SENSEX weekly options on BSE; before this row the desk's index list had no SENSEX, so the 8 Oct
chime rule treated a SENSEX idea as a stock idea. The row must make SENSEX an INDEX without starting anything new:
no option_root (the contract-facts refresh reads only the Kite NFO list) and enabled false. T-3662: market-data records
its option chain from the BFO list (kite_option_name, kite_names.chain_root)."""
from __future__ import annotations

from pathlib import Path

import yaml

from ideas.instruments import InstrumentRegistry

SHIPPED = Path(__file__).resolve().parents[2] / "config" / "instruments.yaml"


def _sensex_row() -> dict:
    rows = yaml.safe_load(SHIPPED.read_text(encoding="utf-8"))["instruments"]
    return next(r for r in rows if r.get("instrument_id") == "SENSEX")


def test_sensex_row_carries_the_verified_bse_facts():
    row = _sensex_row()
    assert row["segment"] == "INDEX" and row["exchange"] == "BSE"
    assert row["zerodha_symbol"] == "BSE:SENSEX" and row["zerodha_token"] == 265
    assert row["kite_option_exchange"] == "BFO" and row["kite_option_name"] == "SENSEX"
    assert row["strike_step"] == 100 and row["lot_size"] == 20


def test_sensex_starts_no_scanning_or_facts_refresh_but_its_chain_is_recorded_on_bfo():
    from shared.contracts.kite_names import chain_exchange, chain_root
    row = _sensex_row()
    assert row["enabled"] is False
    assert "option_root" not in row
    assert (chain_root(row), chain_exchange(row)) == ("SENSEX", "BFO")
    reg = InstrumentRegistry(SHIPPED)
    assert "SENSEX" not in reg.option_roots()
    assert "SENSEX" not in {i.instrument_id for i in reg.enabled_instruments()}
    assert reg.config_instrument("SENSEX").segment == "INDEX"
    assert reg.validate_zerodha_symbol("BSE:SENSEX") == "SENSEX"
