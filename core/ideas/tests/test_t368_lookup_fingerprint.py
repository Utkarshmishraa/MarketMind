"""T-368: cached backtest evidence is valid only for its validation/split/cost fingerprint (the lookup view records
the fingerprint the jobs container computes over today's inputs, T-3004)."""
from __future__ import annotations

from datetime import datetime, timezone

from shared.contracts import backtest_lookup


def _view(expected, recorded=None):
    stats = {"generated_at": datetime.now(timezone.utc).isoformat(), "config_version": "same-backtest-config",
             "layers": {"MODELLED|5minute": {}},
             "symbols": {"AAA": {"STAGED_BREAKOUT|CE": {"MODELLED|5minute": {"development": {"n": 3}, "holdout": None}}}},
             "universe": {}}
    if recorded is not None:
        stats["evidence_fingerprint"] = recorded
    return {"config_version": "same-backtest-config", "expected_fingerprint": expected, "lookup": {}, "stats": stats}


def _lookup(view):
    return backtest_lookup.answer(view, "AAA", "STAGED_BREAKOUT", "CE", "OPTION")


def test_legacy_stats_without_split_fingerprint_are_stale():
    result = _lookup(_view("current-fingerprint"))
    assert result["status"] == "STALE"
    assert "missing" in result["reason"] and "validation/split/cost" in result["reason"]


def test_cached_stats_are_stale_as_soon_as_validation_split_or_cost_fingerprint_changes():
    before = _lookup(_view("fingerprint-before-config-change", "fingerprint-before-config-change"))
    after = _lookup(_view("fingerprint-after-validation-split-or-cost-change", "fingerprint-before-config-change"))
    assert before["status"] == "OK"
    assert after["status"] == "STALE"
    assert "validation/split/cost" in after["reason"]
