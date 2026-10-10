"""Validation protocol (T-184 with T-052): chronological holdout, walk-forward on development sessions only,
holdout evaluated once, rule baseline compared on the same sessions.

- Sessions are split with ``replay_lab.splits.chronological_split`` (``config/validation.yaml``: the most recent
  ``holdout_fraction`` of sessions is the holdout). Fold construction, feature scaling, EV averages and the
  descriptive regime tables use development sessions only.
- The holdout is scored once by a model fitted on all development rows. Each evaluation is appended to a
  ledger; a second evaluation of the same holdout sessions is refused unless explicitly allowed, and is then
  reported as a repeat.
- Baseline = the current rule ranking (first-come within the session, ties by breakout strength). Both pick
  their top-k per test session; the comparison is net rupees after costs and T1-before-stop rate.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from orchestrator.ideas.series import IST
from replay_lab.selection.model import auc, brier, fit, log_loss, reliability, score_rows
from replay_lab.splits import calibration_sessions, embargo_sessions, embargoed_split, load_validation, walk_forward


def labelled(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("label") is not None and r.get("net_rupees") is not None]


def _sessions(rows: list[dict]) -> list[str]:
    return sorted({r["session"] for r in rows})


def _pick(rows: list[dict], key, k: int, reverse: bool) -> list[dict]:
    by_session: dict[str, list[dict]] = {}
    for row in rows:
        by_session.setdefault(row["session"], []).append(row)
    picked = []
    for items in by_session.values():
        picked += sorted(items, key=key, reverse=reverse)[:k]
    return picked


def selection_summary(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0, "t1_rate": None, "mean_net_rupees": None, "total_net_rupees": 0.0, "worst_rupees": None}
    net = np.array([float(r["net_rupees"]) for r in rows])
    return {"n": len(rows), "t1_rate": round(float(np.mean([r["label"] for r in rows])), 3),
            "mean_net_rupees": round(float(net.mean()), 2), "total_net_rupees": round(float(net.sum()), 2),
            "worst_rupees": round(float(net.min()), 2)}


def compare(scored: list[dict], k: int) -> dict:
    """Model top-k (by EV) vs baseline top-k (rule order) vs every labelled idea, per the same sessions."""
    model = _pick(scored, lambda r: r["expected_value_rupees"], k, True)
    published = [r for r in model if r["would_publish"]]
    baseline = _pick(scored, lambda r: r["baseline_order"], k, False)
    return {"model_top_k": selection_summary(model), "model_top_k_above_publish_threshold": selection_summary(published),
            "baseline_top_k": selection_summary(baseline), "all_labelled": selection_summary(scored)}


def _fit_or_reason(train: list[dict], features: list[str], config: dict):
    if len(train) < config["model"]["min_train_rows"]:
        return None, f"only {len(train)} labelled training rows (< model.min_train_rows {config['model']['min_train_rows']})"
    if len({r["label"] for r in train}) < 2:
        return None, "training rows contain a single outcome class"
    return fit(train, features, config), None


def probability_metrics(scored: list[dict], bins: int) -> dict:
    if not scored:
        return {"n": 0}
    p = np.array([r["p_t1_before_stop"] for r in scored])
    y = np.array([float(r["label"]) for r in scored])
    return {"n": len(scored), "brier": brier(p, y), "log_loss": log_loss(p, y), "auc": auc(p, y),
            "base_rate": round(float(y.mean()), 3), "reliability": reliability(p, y, bins)}


def regime_table(rows: list[dict]) -> list[dict]:
    """Outcome rate and net per family × alignment with the NIFTY and the symbol's own daily trend."""
    out = []
    for key in ("nifty_trend_aligned", "own_trend_aligned"):
        groups: dict[tuple, list[dict]] = {}
        for row in rows:
            groups.setdefault((row["family"], row.get(key)), []).append(row)
        for (family, value), items in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
            out.append({"alignment": key, "family": family,
                        "value": {1: "ALIGNED", -1: "AGAINST", 0: "NEUTRAL/RANGE"}.get(value, "UNKNOWN"),
                        **selection_summary(items)})
    by_regime: dict[str, list[dict]] = {}
    for row in rows:
        by_regime.setdefault(row.get("regime") or "UNKNOWN", []).append(row)
    out += [{"alignment": "session_regime", "family": "ALL", "value": regime, **selection_summary(items)}
            for regime, items in sorted(by_regime.items())]
    return out


def _digest(rows: list[dict]) -> str:
    payload = json.dumps([(r["idea_id"], r["label"], r["net_rupees"]) for r in sorted(rows, key=lambda r: r["idea_id"])])
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def run(rows: list[dict], config: dict, out_dir: Path, min_train: int | None = None, step: int | None = None,
        allow_holdout_repeat: bool = False, evaluate_holdout: bool = True) -> dict:
    validation = load_validation()
    split_cfg, minimum = validation["split"], validation["minimum_sample"]
    canonical_min_train = int(split_cfg["walk_forward_min_train"])
    min_train = int(min_train or canonical_min_train)
    step = int(step or split_cfg["walk_forward_step"])
    features = list(config["features"]["model_inputs"])
    k = int(config["walk_forward"]["compare_top_k"])
    bins = int(config["model"]["calibration_bins"])
    data = labelled(rows)
    sessions = _sessions(data)
    split_result = embargoed_split(sessions, float(split_cfg["holdout_fraction"]),
                                   calibration_sessions(validation), embargo_sessions(validation))
    dev_sessions, embargoed_sessions, holdout_sessions = (split_result["development"], split_result["embargo"],
                                                          split_result["holdout"])
    dev_set, holdout_set = set(dev_sessions), set(holdout_sessions)
    dev = [r for r in data if r["session"] in dev_set]
    holdout = [r for r in data if r["session"] in holdout_set]
    status = []
    if len(sessions) < int(minimum["sessions"]):
        status.append(f"INSUFFICIENT_SAMPLE: {len(sessions)} labelled sessions < {minimum['sessions']} required "
                      f"(config/validation.yaml minimum_sample.sessions); results prove the pipeline only")
    if len(dev) < int(minimum["development_trades"]):
        status.append(f"INSUFFICIENT_TRADES: {len(dev)} development trades < {minimum['development_trades']}")
    if min_train < canonical_min_train:
        status.append(f"DIAGNOSTIC: walk-forward min_train {min_train} < validated {canonical_min_train}")

    folds, out_of_fold = [], []
    for train_sessions, test_sessions in walk_forward(dev_sessions, min_train, step, exclude_holdout=False,
                                                       embargo=split_result["embargo_sessions"]):
        train = [r for r in dev if r["session"] in set(train_sessions)]
        test = [r for r in dev if r["session"] in set(test_sessions)]
        model, reason = _fit_or_reason(train, features, config)
        fold = {"train_sessions": train_sessions, "test_sessions": test_sessions, "train_rows": len(train),
                "test_rows": len(test)}
        if model is None:
            fold["skipped"] = reason
        else:
            scored = score_rows(model, test, config)
            out_of_fold += scored
            fold.update(compare(scored, k), probability=probability_metrics(scored, bins))
        folds.append(fold)
    if not folds:
        status.append(f"NO_FOLDS: {len(dev_sessions)} development sessions <= min_train {min_train}")

    report = {"generated_at": datetime.now(IST).isoformat(), "mode": "SHADOW — report only, no live effect",
              "config_version": config["config_version"], "algorithm_version": config.get("algorithm_version"),
              "model_type": config["model"]["type"], "features": features, "status": status or ["OK"],
              "split": {"rule": split_result["rule"], "holdout_fraction": split_cfg["holdout_fraction"],
                        "development_sessions": dev_sessions, "embargo_sessions": embargoed_sessions,
                        "holdout_sessions": holdout_sessions, "embargo_length": split_result["embargo_sessions"],
                        "min_train": min_train, "step": step},
              "rows": {"labelled": len(data), "development": len(dev), "holdout": len(holdout),
                       "unlabelled": len(rows) - len(data)},
              "walk_forward": {"folds": folds, "out_of_fold": {**compare(out_of_fold, k),
                                                                "probability": probability_metrics(out_of_fold, bins)}
                               if out_of_fold else None},
              "regime_development": regime_table(dev), "publish_thresholds": config["publish"],
              "compare_top_k": k}

    final, reason = _fit_or_reason(dev, features, config)
    report["final_model"] = ({"skipped": reason} if final is None else
                             {"train_rows": final.train_rows, "train_t1_rate": round(final.train_positive_rate, 3),
                              "intercept": round(final.intercept, 4), "avg_win_rupees": round(final.avg_win, 2),
                              "avg_loss_rupees": round(final.avg_loss, 2), "dropped_features": final.dropped,
                              "coefficients": final.explain()})
    if evaluate_holdout:
        report["holdout"] = _evaluate_holdout(final, reason, holdout, holdout_sessions, config, out_dir, k, bins,
                                              allow_holdout_repeat)
    if final is not None:
        latest = max(_sessions(rows)) if rows else None
        ranking = sorted(score_rows(final, [r for r in rows if r["session"] == latest], config),
                         key=lambda r: -r["expected_value_rupees"])
        report["ranking_file"] = str(_write_ranking(ranking, latest, config, out_dir))
    return report


def _evaluate_holdout(model, reason, holdout, holdout_sessions, config, out_dir: Path, k, bins, allow_repeat) -> dict:
    if not holdout_sessions:
        return {"skipped": "no holdout sessions"}
    if model is None:
        return {"skipped": f"no development model ({reason}); holdout left untouched"}
    ledger = out_dir / config["walk_forward"]["holdout_ledger"]
    previous = []
    if ledger.is_file():
        previous = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line.strip()]
    same = [p for p in previous if p["holdout_sessions"] == holdout_sessions]
    if same and not allow_repeat:
        return {"skipped": f"holdout {holdout_sessions} already evaluated {len(same)} time(s) "
                           f"(first {same[0]['evaluated_at']}); rerun with --allow-holdout-repeat to report a repeat"}
    scored = score_rows(model, holdout, config)
    result = {"sessions": holdout_sessions, "evaluation_number": len(same) + 1,
              "repeat_warning": "holdout already seen — this is no longer an untouched test" if same else None,
              **compare(scored, k), "probability": probability_metrics(scored, bins),
              "regime": regime_table(holdout)}   # descriptive T-188 tables for holdout sessions, read once here
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"evaluated_at": datetime.now(IST).isoformat(), "holdout_sessions": holdout_sessions,
                                 "config_version": config["config_version"], "rows_digest": _digest(holdout),
                                 "model_top_k_mean_net": result["model_top_k"]["mean_net_rupees"]}) + "\n")
    return result


def _write_ranking(ranking: list[dict], session: str | None, config: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"ranking_{session}.json"
    keep = ("idea_id", "session", "symbol", "family", "contract", "signal_at", "entry", "stop", "t1",
            "p_t1_before_stop", "expected_value_rupees", "would_publish", "baseline_order")  # no outcomes: the
    # latest session is usually holdout, and its results belong only to the once-only holdout evaluation
    path.write_text(json.dumps({"mode": "SHADOW — ranking for review only; does not change live alerts",
                                "config_version": config["config_version"], "session": session,
                                "publish_thresholds": config["publish"],
                                "ideas": [{k: r.get(k) for k in keep} for r in ranking]}, indent=1, default=str),
                    encoding="utf-8")
    return path
