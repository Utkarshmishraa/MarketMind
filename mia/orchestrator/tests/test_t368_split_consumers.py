"""T-368 regressions: all evaluation callers must honor the shared embargoed split."""
from __future__ import annotations

import hashlib
import json

from replay_lab.backtest import certify, stats
from replay_lab.backtest.certify import format_report
from replay_lab.selection import walkforward as selection
from replay_lab.tools import promote
from replay_lab.splits import SPLIT_RULE


def _days(count=12):
    return [f"2026-10-{day:02d}" for day in range(1, count + 1)]


def _trade(day, **extra):
    return {"session": day, "entry_at": f"{day}T10:00:00+05:30", "symbol": "AAA",
            "family": "STAGED_BREAKOUT", "side": "CE", "layer": "MODELLED", "interval": "5minute",
            "regime_key": "UP|NORMAL", "outcome": "T1_BEFORE_STOP", "net_rupees": 10.0,
            **extra}


def test_current_fingerprint_covers_canonical_versioned_inputs(monkeypatch):
    config = {"config_version": "backtest-v1"}
    costs = {"config_version": "costs-v2"}
    validation = {"split": {"holdout_fraction": 0.25, "calibration_sessions": ["2026-10-04"]},
                  "labelling": {"horizon_sessions": 2}}
    monkeypatch.setattr(stats, "load_config", lambda: config)
    monkeypatch.setattr(stats, "load_costs", lambda: costs)
    monkeypatch.setattr(stats, "load_validation", lambda: validation)
    payload = {"backtest": "backtest-v1", "costs": "costs-v2", "split": validation["split"],
               "labelling": validation["labelling"], "rule": SPLIT_RULE}
    expected = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                         default=str).encode()).hexdigest()[:12]

    assert stats.current_fingerprint() == expected
    assert stats.current_fingerprint(config) == expected


def test_stats_builder_excludes_embargo_sessions_from_both_partitions(monkeypatch):
    days = _days()
    monkeypatch.setattr(stats, "load_validation", lambda: {
        "split": {"holdout_fraction": 0.25, "calibration_sessions": [days[3]], "embargo_sessions": 2},
        "labelling": {"horizon_sessions": 2}})
    monkeypatch.setattr(stats, "current_fingerprint", lambda config=None: "fingerprint")
    result = stats.build([_trade(day) for day in days], {"config_version": "bt"})

    assert result["evidence_fingerprint"] == "fingerprint"
    assert result["split"]["rule"] == SPLIT_RULE
    assert result["split"]["development"]["sessions"] == 6     # T-2349: the calibration session is in neither set
    assert result["split"]["embargo"]["sessions"] == 2
    assert result["split"]["holdout"]["sessions"] == 3
    assert result["layers"]["MODELLED|5minute"]["embargo"]["sessions"] == 2
    group = result["universe"]["STAGED_BREAKOUT|CE"]["MODELLED|5minute"]
    assert group["development"]["n"] == 6
    assert group["holdout"]["n"] == 3


def test_month_fold_metrics_never_include_training_or_embargo_rows_from_first_month():
    sessions = ([f"2026-01-{day:02d}" for day in range(1, 7)]
                + [f"2026-02-{day:02d}" for day in range(1, 7)]
                + [f"2026-03-{day:02d}" for day in range(1, 5)])

    # min_train=6 and a two-session gap make February's first sessions train/gap; only March is a whole test month.
    assert stats.month_folds(sessions, min_train=6, embargo=2) == ["2026-03"]


def test_gate_cells_and_certification_report_the_shared_embargo(monkeypatch):
    days = _days()
    validation = {"split": {"holdout_fraction": 0.25, "calibration_sessions": [days[3]],
                            "embargo_sessions": 2, "walk_forward_min_train": 2},
                  "labelling": {"horizon_sessions": 2}, "minimum_sample": {"holdout_trades": 1},
                  "backtest_gate": {"fdr_q": 0.1}}
    monkeypatch.setattr(stats, "load_validation", lambda: validation)
    gate = {"gate_cache": {"development_only": True}, "bootstrap": {}}
    cells = stats.gate_cells([_trade(day) for day in days], gate, holdout_fraction=0.25,
                             calibration=[days[3]], min_train=2)
    assert cells["split_rule"] == SPLIT_RULE
    assert cells["embargo"]["sessions"] == 2
    assert cells["trades_used"] == 6

    library = {"families": {"STAGED_BREAKOUT": {"status": "UNPROVEN"}}, "classes": {}}
    certified = certify.certify([_trade(day, market_regime="TREND_UP") for day in days],
                                {"layers": {"OPTION": "MODELLED|5minute"}, "min_trades": 1}, {},
                                validation, library, "v1", lambda _key: None)
    assert certified["split_rule"] == SPLIT_RULE
    assert certified["embargo"]["sessions"] == 2
    assert certified["holdout"]["sessions"] == 3


def test_selection_and_promotion_use_embargo_between_training_and_evaluation(tmp_path, monkeypatch):
    days = _days(16)
    validation = {"split": {"holdout_fraction": 0.25, "calibration_sessions": [days[3]],
                            "embargo_sessions": 2, "walk_forward_min_train": 2, "walk_forward_step": 1},
                  "labelling": {"horizon_sessions": 2},
                  "minimum_sample": {"sessions": 1, "development_trades": 1, "holdout_trades": 1},
                  "promotion": {"min_expectancy_gain_rupees": 0, "max_drawdown_tolerance_rupees": 0,
                                "min_fold_win_share": 0}}
    monkeypatch.setattr(selection, "load_validation", lambda: validation)
    selection_cfg = {"config_version": "test-v1", "features": {"model_inputs": []}, "walk_forward": {"compare_top_k": 1,
                       "holdout_ledger": "holdout.jsonl"},
                     "model": {"calibration_bins": 5, "min_train_rows": 1000, "type": "test"},
                     "publish": {}}
    rows = [{"session": day, "label": 1, "net_rupees": 1, "idea_id": str(i), "family": "TEST"} for i, day in enumerate(days)]
    report = selection.run(rows, selection_cfg, tmp_path, evaluate_holdout=False)
    assert report["split"]["rule"] == SPLIT_RULE
    assert len(report["split"]["embargo_sessions"]) == 2
    indexes = {day: i for i, day in enumerate(days)}
    for fold in report["walk_forward"]["folds"]:
        train, test = fold["train_sessions"], fold["test_sessions"]
        assert indexes[test[0]] - indexes[train[-1]] > 1

    promoted = promote.evaluate(days, [{"session": day, "net_rupees": 1} for day in days],
                                [{"session": day, "net_rupees": 1} for day in days], validation)
    assert promoted["split_rule"] == SPLIT_RULE
    assert len(promoted["embargo_sessions"]) == 2
    for fold in promoted["walk_forward"]["folds"]:
        train_end, test_start = fold["train"][-1], fold["test"][0]
        assert indexes[test_start] - indexes[train_end] > 1



def test_certification_eligibility_is_labeled_as_policy_not_edge_evidence():
    report = {"config_version": "test", "mode": "REPORT", "report_file": "report.json",
              "cells": [], "certification": {}, "track_record": {}}

    output = format_report(report)

    assert "policy-eligible (thresholds + certified + owner approved) 0" in output
    assert "not evidence of strategy edge" in output
