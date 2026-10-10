"""T-368: cached backtest evidence is valid only for its validation/split/cost fingerprint."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from replay_lab.backtest import lookup, stats as stats_module


def _write_stats(path, evidence_fingerprint=None):
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "config_version": "same-backtest-config",
        "layers": {"MODELLED|5minute": {}},
        "symbols": {
            "AAA": {
                "STAGED_BREAKOUT|CE": {
                    "MODELLED|5minute": {
                        "development": {"n": 3},
                        "holdout": None,
                    }
                }
            }
        },
        "universe": {},
    }
    if evidence_fingerprint is not None:
        payload["evidence_fingerprint"] = evidence_fingerprint
    path.write_text(json.dumps(payload), encoding="utf-8")


def _lookup(path):
    return lookup.backtest_for(
        "AAA",
        "STAGED_BREAKOUT",
        "CE",
        "OPTION",
        config={"config_version": "same-backtest-config", "lookup": {"cache_seconds": 600}},
        stats_path=path,
    )


def test_legacy_stats_without_split_fingerprint_are_stale(tmp_path, monkeypatch):
    path = tmp_path / "stats.json"
    _write_stats(path)
    monkeypatch.setattr(stats_module, "current_fingerprint", lambda: "current-fingerprint")
    lookup.reset_cache()

    result = _lookup(path)

    assert result["status"] == "STALE"
    assert "missing" in result["reason"] and "validation/split/cost" in result["reason"]
    lookup.reset_cache()


def test_cached_stats_are_stale_as_soon_as_validation_split_or_cost_fingerprint_changes(tmp_path, monkeypatch):
    path = tmp_path / "stats.json"
    current = {"value": "fingerprint-before-config-change"}
    monkeypatch.setattr(stats_module, "current_fingerprint", lambda: current["value"])
    _write_stats(path, evidence_fingerprint=current["value"])
    lookup.reset_cache()

    before = _lookup(path)
    current["value"] = "fingerprint-after-validation-split-or-cost-change"
    after = _lookup(path)  # The file remains cached; compatibility must be re-evaluated on every lookup.

    assert before["status"] == "OK"
    assert after["status"] == "STALE"
    assert "validation/split/cost" in after["reason"]
    lookup.reset_cache()