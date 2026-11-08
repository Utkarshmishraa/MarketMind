"""T-415: every configured index (config/instruments.yaml segment INDEX rows, enabled or not) is an index, so SENSEX
(T-409) is one: no volume-based quantity. Unreadable/missing yaml falls back to the fixed INDEX_ROOTS set without
raising."""
from __future__ import annotations

from ideas.ideas import index_targets

FIXED = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")


def test_configured_indices_including_sensex_are_index_and_stocks_are_not():
    for symbol in ("SENSEX", "NIFTY", "NIFTY 50", "BANKNIFTY", *FIXED):
        assert index_targets.is_index_symbol(symbol), symbol
    for symbol in ("RELIANCE", "TATASTEEL"):
        assert not index_targets.is_index_symbol(symbol), symbol
    assert "SENSEX" in index_targets.configured_index_roots()


def test_stock_only_yaml_keeps_the_fixed_indices(tmp_path):
    path = tmp_path / "instruments.yaml"
    path.write_text("instruments:\n  - instrument_id: RELIANCE\n    underlying: RELIANCE\n    segment: EQUITY\n",
                    encoding="utf-8")
    assert index_targets.configured_index_roots(str(path)) == frozenset()
    for symbol in FIXED:
        assert index_targets.is_index_symbol(symbol, path=path), symbol
    assert not index_targets.is_index_symbol("SENSEX", path=path)
    assert not index_targets.is_index_symbol("RELIANCE", path=path)


def test_unreadable_or_missing_yaml_falls_back_without_raising(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("instruments: [unclosed\n", encoding="utf-8")
    for path in (bad, tmp_path / "missing.yaml", tmp_path):   # malformed, missing, a directory
        assert index_targets.configured_index_roots(str(path)) == frozenset()
        for symbol in FIXED:
            assert index_targets.is_index_symbol(symbol, path=path), symbol

