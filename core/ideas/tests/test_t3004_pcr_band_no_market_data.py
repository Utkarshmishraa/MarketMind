"""T-3004 (audit F15, 6 Nov 2026): the ideas service labels a PCR with the one Market Insight band without importing the
market-data package in-process. The band, its config path and the inclusive vote live in shared.contracts.pcr_band, and
market_data.signals uses the very same objects. Old code: ideas.market_context imported market_data.signals (vote_band,
load_config), so with the market_data package unavailable the Desk's PCR label raised ImportError."""
from __future__ import annotations

import sys

from ideas import market_context as mc
from shared.contracts import pcr_band


def test_the_desk_pcr_label_needs_no_market_data_package(monkeypatch):
    for name in [n for n in sys.modules if n == "market_data" or n.startswith("market_data.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "market_data", None)   # any import of it now raises ImportError
    out = mc.pcr_band(1.25)
    assert (out["band"], out["bias"]) == ("PUT_HEAVY", "BULLISH")
    assert mc.pcr_band(0.8)["band"] == "CALL_HEAVY" and mc.pcr_band(1.0)["band"] == "BALANCED"


def test_market_insight_votes_use_the_same_band_objects():
    from market_data import signals
    assert signals.vote_band is pcr_band.vote_band and signals.PCR_BAND is pcr_band.PCR_BAND
    assert signals.CONFIG_PATH == pcr_band.CONFIG_PATH


def test_a_missing_or_partial_config_falls_back_to_the_band(tmp_path):
    assert pcr_band.cut_offs(tmp_path / "absent.yaml") == (1.2, 0.8)
    partial = tmp_path / "insight_signals.yaml"
    partial.write_text("votes:\n  pcr_bullish_above: 1.5\n", encoding="utf-8")
    assert pcr_band.cut_offs(partial) == (1.5, 0.8)
    assert [pcr_band.vote_band(x, 1.2, 0.8) for x in (1.2, 1.19, 0.8, None)] == [1, 0, -1, None]
