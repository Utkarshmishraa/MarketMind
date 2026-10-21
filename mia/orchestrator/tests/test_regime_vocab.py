"""T-279 (FT-46): one dated regime vocabulary; rename only, no decision input changes."""
from __future__ import annotations

import pytest

from orchestrator import regime_vocab
from orchestrator.contracts import MarketRegime


@pytest.mark.parametrize("native,canonical", [("TRENDING_BULLISH", "TREND_UP"), ("TRENDING_BEARISH", "TREND_DOWN"),
                                              ("RANGE_BOUND", "RANGE"), ("BREAKOUT", "UNMAPPED"),
                                              ("HIGH_VOLATILITY", "UNMAPPED"), ("UNCERTAIN", "UNMAPPED")])
def test_live_labels_map_into_gate_vocabulary_or_stay_unmapped(native, canonical):
    got = regime_vocab.to_canonical(native, "ORCHESTRATOR_LIVE", "2026-10-06T09:00:00+00:00")
    assert got["canonical"] == canonical and got["native"] == native
    assert got["as_of"] == "2026-10-06T09:00:00+00:00" and got["vocabulary"] == "BACKTEST_GATE"


def test_every_live_regime_is_handled_explicitly():
    for member in MarketRegime:
        assert regime_vocab.to_canonical(member.value)["canonical"] in (*regime_vocab.CANONICAL_TRENDS, regime_vocab.UNMAPPED)


def test_gate_labels_pass_through_and_foreign_labels_are_unmapped():
    assert regime_vocab.to_canonical("TREND_DOWN|NORMAL_VOL", "BACKTEST_GATE")["canonical"] == "TREND_DOWN"
    assert regime_vocab.to_canonical("TRENDING_LOW", "SERVER_WEALTH")["canonical"] == "UNMAPPED"
    assert regime_vocab.to_canonical(None)["canonical"] == "UNAVAILABLE"


def test_evidence_regime_is_dated_and_never_fabricated():
    assert regime_vocab.evidence_regime(None, "x") is None
    got = regime_vocab.evidence_regime({"regime": "TRENDING_BULLISH", "confidence": "STRONG"}, "2026-10-06T09:00:00+00:00")
    assert got["canonical"] == "TREND_UP" and got["as_of"] == "2026-10-06T09:00:00+00:00" and got["native"] == "TRENDING_BULLISH"


def test_gate_decision_inputs_untouched():
    """The gate builds its regime from daily bars and never imports this module."""
    import inspect
    from orchestrator.ideas import backtest_gate
    assert "regime_vocab" not in inspect.getsource(backtest_gate)
