"""Options lane regime router words (replay of 9 and 13 Nov 2026, live build c5e60016): at the 09:20 close NIFTY's
classifier read all 260 closed 5-minute bars and said UNCERTAIN (unmapped in ideas.regime_vocab, so "unknown"), and the
refusal said "no closed 5-minute bars to classify", a data gap that was not there. Fails on the old code (those words).

The trigger still fails closed with check ``regime`` (no rule for that state); only what it says changes. Fixed values,
no clock, no network; SIMULATED."""
from __future__ import annotations

from ideas.ideas.option_lane import qualify

UNCERTAIN_INPUTS = {"atr_pct": 0.12, "bar_close": "2026-11-13T09:20:00+05:30", "candles": 260,
                    "classifier": "UNCERTAIN", "close": 25122.2, "label": "unknown", "supertrend_crossover": True}


def _refused(inputs):
    facts = {"regime": "unknown", "classifier_inputs": inputs, "version": "225165d800cb",
             "rule": "unknown regime: fail closed"}
    return qualify.refused_by_regime("unknown", facts)


def test_an_uncertain_classifier_is_refused_with_its_own_words_not_a_data_gap():
    q = _refused(UNCERTAIN_INPUTS)
    assert not q.passed and q.failed == qualify.REGIME          # still fails closed
    assert "no closed 5-minute bars" not in q.words
    assert "uncertain" in q.words and "UNCERTAIN" in q.words and "260 closed NIFTY 5-minute bars" in q.words
    assert q.facts["refusal"] in q.words and q.facts["regime"] == "unknown"


def test_missing_bars_and_too_few_bars_keep_their_words():
    assert "no closed 5-minute bars to classify" in _refused({"why": "no NIFTY 5-minute bars"}).words
    assert "no closed 5-minute bars to classify" in _refused(None).words
    few = {"why": "fewer than 260 closed NIFTY 5-minute bars (120)", "closed_bars": 120, "needed": 260}
    assert few["why"] in _refused(few).words


def test_a_downtrend_keeps_the_owner_words():
    q = qualify.refused_by_regime("downtrend", {"regime": "downtrend",
                                                "classifier_inputs": {"classifier": "TRENDING_BEARISH"}})
    assert q.words == f"Not alerted: {qualify.OFF_WORDS['downtrend']}" and q.failed == qualify.REGIME
