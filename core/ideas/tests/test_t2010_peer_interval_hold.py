"""T-2010 (P0, expert review 26 Oct 2026 section 2c): the backtest gate's PEER fallback shrank the expectancy toward
the symbol's own cell but left ci_low / ci_high / stressed as the raw peer figures, and enforce_negative held only on
that single point figure. Live: SONACOMS STAGED_BREAKOUT IDEA 10:14 showed expectancy +17 while its interval was
-360..-86 and stressed -365, and was routed UNCHANGED -> PENDING_APPROVAL (an actionable alert).

Pinned here: every figure of a PEER verdict is shrunk by the one rule (the expectancy lies inside its interval).
T-3591 (D-013) deleted enforce_negative and its hold rule; the figures stay labels on the card.
Old code: the interval stayed raw (expectancy outside it).

Synthetic cells only (SIMULATED test data). Nothing reaches Kite or any network and nothing places orders.
"""
from backtest.core import live_verdict
from ideas.tests.test_backtest_gate import BT, bundle, good_cell, verdict  # noqa: F401

K = BT["gate_cache"]["peer"]["shrinkage_k"]


def peer_cell(**over):
    return good_cell(scope="SECTOR", symbol="SECTOR:Defence", n=301, symbols=6, **over)


def test_peer_fallback_shrinks_the_interval_and_stressed_figure_too():
    own = good_cell(n=5, expectancy=-634.0, ci_low=-900.0, ci_high=-400.0, stressed_expectancy=-800.0)
    peer = peer_cell(expectancy=120.0, ci_low=60.0, ci_high=180.0, stressed_expectancy=50.0)
    used = verdict(bun=bundle(own=own, peer=peer, peer_kind="sector", peer_name="Defence"))
    assert used["cell"]["source"] == "PEER"
    shrink = lambda o, p: round((5 * o + K * p) / (5 + K), 2)   # noqa: E731
    assert used["expectancy"] == shrink(-634.0, 120.0)
    assert used["ci_low"] == shrink(-900.0, 60.0) and used["ci_high"] == shrink(-400.0, 180.0)   # old: 60 / 180 raw
    assert used["stressed_expectancy"] == shrink(-800.0, 50.0)                                      # old: 50 raw
    assert used["ci_low"] <= used["expectancy"] <= used["ci_high"]
    assert live_verdict.hold_figures(used)["ci_high"] == used["ci_high"]
