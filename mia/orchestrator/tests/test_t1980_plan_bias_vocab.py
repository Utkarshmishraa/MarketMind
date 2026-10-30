"""T-1980: the NIFTY plan's Bias read 'Not available: regime value is not one of the supported labels' while the live
regime was LOW_VOLATILITY (26 Oct). The bias is the regime owner's word (orchestrator.regime_vocab): every label the
live classifier can emit either gives its trend word, or stays UNAVAILABLE with regime_vocab's plain reason naming the
label. Fixtures only (SIMULATED snapshots, fixed clock); no Kite, no network."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from orchestrator import premarket_plan as pp, regime_vocab
from orchestrator.contracts import MarketRegime

NOW = datetime(2026, 10, 26, 5, 11, tzinfo=timezone.utc)   # 10:41 IST
AT = "2026-10-26T10:40:00+05:30"


def _bias(label: str) -> dict:
    plan = pp.build_plan({"regime": {"regime": label, "confidence": "WEAK"}, "regime_at": AT}, NOW)
    return plan["morning_brief"]["bias"]


@pytest.mark.parametrize("label", [m.value for m in MarketRegime])
def test_every_emitted_regime_label_gives_the_vocabulary_word_or_a_plain_reason(label):
    bias = _bias(label)
    canonical = regime_vocab.to_canonical(label)["canonical"]
    assert bias["native"] == label and bias["as_of"] == AT
    if canonical in ("TREND_UP", "TREND_DOWN", "RANGE"):
        assert bias["value"] == canonical and bias["reason"] is None
    else:
        assert bias["value"] == "UNAVAILABLE"
        assert label.replace("_", " ") in bias["reason"]                       # old: generic text, label not named
        assert "not one of the supported labels" not in bias["reason"]


def test_a_label_without_direction_names_the_regime_in_plain_words():
    # live 26 Oct this was LOW_VOLATILITY; since T-2282 (owner 30 Oct) that label is RANGE, so HIGH_VOLATILITY shows it
    bias = _bias("HIGH_VOLATILITY")
    assert bias["value"] == "UNAVAILABLE"
    assert bias["reason"].startswith("the live regime is HIGH VOLATILITY")   # old: 'regime value is not one of ...'


def test_trend_labels_still_show_the_word():
    assert _bias("TRENDING_BULLISH")["value"] == "TREND_UP"
    assert _bias("BREAKDOWN_FORMING")["value"] == "TREND_DOWN"
    assert _bias("RANGE_BOUND")["value"] == "RANGE"


def test_session_plan_bias_carries_the_same_reason():
    plan = pp.build_plan({"regime": {"regime": "UNCERTAIN"}, "regime_at": AT}, NOW)
    assert plan["backdrop"]["regime"]["reasons"]["canonical"] == regime_vocab.no_trend_reason(
        regime_vocab.to_canonical("UNCERTAIN"))
    assert "UNCERTAIN" in plan["morning_brief"]["bias"]["reason"]
