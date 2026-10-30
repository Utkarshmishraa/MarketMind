"""T-2282 / T-2272 (owner 30 Oct 2026): the live regime LOW_VOLATILITY counts as RANGE (sideways: both sides allowed,
range-day handling), not UNKNOWN. regime.classify_regime gives it only for trend score -1..1, the RANGE_BOUND scores.
Live 30 Oct 10:20-10:35 it read UNMAPPED, so the idea's regime had no current basis and the AGAINST-trend rule judged it
on nothing. Snapshots, ideas and times here are SIMULATED (fixed clock); no Kite, no network, no orders. Each test
fails on the code before the change."""
from __future__ import annotations

from orchestrator import aiad_validation, regime_vocab
from orchestrator.ideas import intraday_regime
from orchestrator.tests.test_monitor_links import at
from orchestrator.tests.test_t2014_side_cap_and_direction import _config, _inbox, _option, _save, store  # noqa: F401

CFG = {"max_age_minutes": 15.0, "hold_against": True}


def _snapshot(label: str, when: str = "10:20") -> dict:
    return regime_vocab.evidence_regime({"regime": label, "confidence": "WEAK"}, at(when).isoformat())


def test_low_volatility_maps_to_range_in_the_one_vocabulary():
    assert regime_vocab.to_canonical("LOW_VOLATILITY")["canonical"] == "RANGE"          # old: UNMAPPED
    assert regime_vocab.to_canonical("RANGE_BOUND")["canonical"] == "RANGE"
    assert regime_vocab.to_canonical("HIGH_VOLATILITY")["canonical"] == regime_vocab.UNMAPPED   # unchanged
    assert regime_vocab.no_trend_reason(_snapshot("LOW_VOLATILITY")) is None


def test_range_handling_applies_to_low_volatility_both_sides_allowed():
    ce = {"kind": "OPTION", "side": "BUY", "contract": {"option_type": "CE"}}
    pe = {"kind": "OPTION", "side": "BUY", "contract": {"option_type": "PE"}}
    for label in ("LOW_VOLATILITY", "RANGE_BOUND"):
        for idea in (ce, pe):
            out = intraday_regime.assess(idea["kind"], idea["side"], idea["contract"], _snapshot(label),
                                         at("10:22"), CFG, {"market_trend": "TREND_DOWN", "session": "2026-10-29"})
            assert out["regime"]["basis"] == intraday_regime.CURRENT       # old (LOW_VOLATILITY): PREVIOUS_CLOSE
            assert out["alignment"] == intraday_regime.NEUTRAL               # old: AGAINST on yesterday's trend (CE)
            assert out["held"] is False
            assert out["label"].startswith("Market in a range now")


def test_store_raises_both_sides_in_a_low_volatility_session(store, monkeypatch):  # noqa: F811
    _config(monkeypatch, hold_against=True)
    store.regime_source = lambda: _snapshot("LOW_VOLATILITY", "10:03")
    ce, pe = _option(1, side="CE"), _option(2, side="PE")
    _save(store, ce, pe)
    for idea in (ce, pe):
        _etype, status, title, payload = _inbox(store, idea.idea_id)[0]
        fact = payload[intraday_regime.INTRADAY_KEY]
        assert status == "PENDING_APPROVAL" and "AGAINST" not in title
        assert fact["alignment"] == intraday_regime.NEUTRAL                 # old: UNKNOWN (UNMAPPED, no basis)
        assert fact["regime"]["canonical"] == "RANGE" and fact["regime"]["native"] == "LOW_VOLATILITY"
