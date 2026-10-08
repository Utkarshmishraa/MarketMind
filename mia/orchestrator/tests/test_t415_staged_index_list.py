"""T-415: staged ideas recognise every configured index (config/instruments.yaml segment INDEX rows, enabled or not),
so SENSEX (T-409) is an index: index VWAP note, no volume-based path. Unreadable/missing yaml falls back to the fixed
INDEX_ROOTS set without raising."""
from __future__ import annotations

from orchestrator.ideas import staged
from orchestrator.tests.test_t364_index_vwap import STAGED, context, h3_bars

FIXED = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")


def test_configured_indices_including_sensex_are_index_and_stocks_are_not():
    for symbol in ("SENSEX", "NIFTY", "NIFTY 50", "BANKNIFTY", *FIXED):
        assert staged.is_index_symbol(symbol), symbol
    for symbol in ("RELIANCE", "TATASTEEL"):
        assert not staged.is_index_symbol(symbol), symbol
    assert "SENSEX" in staged.configured_index_roots()


def test_stock_only_yaml_keeps_the_fixed_indices(tmp_path):
    path = tmp_path / "instruments.yaml"
    path.write_text("instruments:\n  - instrument_id: RELIANCE\n    underlying: RELIANCE\n    segment: EQUITY\n",
                    encoding="utf-8")
    assert staged.configured_index_roots(str(path)) == frozenset()
    for symbol in FIXED:
        assert staged.is_index_symbol(symbol, path=path), symbol
    assert not staged.is_index_symbol("SENSEX", path=path)
    assert not staged.is_index_symbol("RELIANCE", path=path)


def test_unreadable_or_missing_yaml_falls_back_without_raising(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("instruments: [unclosed\n", encoding="utf-8")
    for path in (bad, tmp_path / "missing.yaml", tmp_path):   # malformed, missing, a directory
        assert staged.configured_index_roots(str(path)) == frozenset()
        for symbol in FIXED:
            assert staged.is_index_symbol(symbol, path=path), symbol


def test_sensex_watch_uses_the_index_vwap_note_even_with_volume():
    setup = staged.find_watch("SENSEX", context("SENSEX", 25000, 24800, 180), h3_bars(1000), "CE", STAGED)
    assert setup is not None
    assert staged.INDEX_VWAP_NOTE in setup.reasons
    assert not any("session VWAP" in r for r in setup.reasons)


def test_sensex_has_no_volume_based_immediate_path():
    setup, at_signal = staged.first_stage("SENSEX", context("SENSEX", 25000, 24800, 180), h3_bars(1000), "CE", STAGED)
    assert at_signal is None and setup is not None
