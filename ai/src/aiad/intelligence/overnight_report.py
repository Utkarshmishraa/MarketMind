"""The overnight experiment folder (T-3623 round 3, owner reviews 15 Nov 2026 night): every file the AI page and the owner read,
built from the night's run outputs. Standard library only. Rerunnable: every file is rewritten from what exists, except the
locked tests, copied once.

    experiment_manifest.json (+ manifest.json)  the plan as run: sets, label definitions, rules fixed before scoring, not done
    dataset_hashes.json            sha256 of every data file
    baselines.json                 FAILS every time, numeric reader and base rate on the exact 620 manifest, the panel (all,
                                   natural mix, hard cases), the audit and Track C's practice alerts
    candidates/<run>.json          one per Track B / C run: every checkpoint's outcome metrics and its pick
    training_metrics.json          loss (diagnostic only), minutes, memory, stops per run
    checkpoint_scores.json         every checkpoint's selection key and outcome metrics, the same rule and examples throughout
    seed_comparison.json           the winning configuration over its seeds: each, mean, standard deviation, worst; the median
    calibration_report.json        the frozen winner's P(hold) spread, Platt calibration and threshold, fitted on the dev panel
    audit_620.json                 the frozen winner on the PRACTICE audit (the 620 was read in round 2: not untouched)
    per_setup_metrics.json, per_example_predictions.jsonl
    explainer_safety_300.json, hallucination_report.json, safety_report.json   Track A's gate and the leak checks
    locked_test.json               the single locked reads (the last step, only after everything is frozen)
    final_report.json (mm.ai_experiment.v1, the AI page's rounds) and final_report.md (plain words); each round's
                                   ``review`` (T-3655, round3_review.py: class rates, confusion, Brier skill, samples, locked, Track C)

    python -m aiad.intelligence.overnight_report pick-config --runs <round3-runs>
    python -m aiad.intelligence.overnight_report calibrate --runs <round3-runs> --run B2-runW1 --step 200
    python -m aiad.intelligence.overnight_report build --exp <dir> --runs <round3-runs> --models <local-data/models> --winner '{..}'
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

from aiad.intelligence import model_rounds, round3_metrics, round3_review, second_opinion

NOT_DONE = ["Q8_0 evaluated for the explainer's GGUF route only; Q4_K_M NOT evaluated: the GGUF writer here produces Q8_0 only, so "
            "the base vs tuned x Q8 / Q4 four-way comparison was not done. Q8_0 results do not establish Q4_K_M performance; "
            "production approval of a Q4 model stays pending its own validation",
            "the explainer's 50-case human read (at least 95 % evidence-supported) is the owner's",
            "Track B holds the net-after-costs label only; the 20 EMA touches (line held) were left out, never mixed in"]
RULES = {"selection": round3_metrics.rank_key.__doc__.split("``table``")[0].strip(),
         "early_stop": "two practice checks in a row without a gain", "start": "every run from the original Qwen3-8B base",
         "seeds": "the winning configuration with new adapter seeds; the median run is kept, never the best seed",
         "tie": "the lower learning rate, then the smaller rank", "audit_pass": round3_metrics.audit_pass.__doc__.split("\n")[0].strip(),
         "calibration": "Platt and the balanced-accuracy threshold fitted on the dev panel only, frozen before the audit",
         "locked": "read once, the last step, only for a frozen winner (Track B: one that passed the audit)"}
SMALL_DATA_C = "Track C: 1,118 alerts over 3 weeks of one rising market: measuring, not proven"


def _read(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _rows(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def _write(p: Path, doc: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def fixed(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return round3_metrics.table(rows, round3_metrics.fixed_readers(rows)) if rows else {}


def baselines_620(a_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The fixed readers on the exact 620 manifest (the panel's audit items + the audit), from Track A's rows (every setup)."""
    rows = [{**r, "numeric_p": model_rounds._numeric_p(r),
             "base_rate": (r["evidence"]["base_rate"].get("ended_above_costs_pct", r["evidence"]["base_rate"].get("held_pct")) / 100)}
            for r in a_rows]
    return fixed(rows)


# ── candidates, configuration pick, seeds ──

def candidate(res: dict[str, Any]) -> dict[str, Any]:
    cks = [c for c in res["checkpoints"] if c["step"] and "panel" in c]
    best = min(cks, key=lambda c: round3_metrics.rank_key(c["panel"])) if cks else None
    return {"run": res["run"], "settings": res["settings"], "steps_total": res["steps_total"],
            "stopped_no_gain": res.get("stopped_no_gain"), "stopped_for_clock": res.get("stopped_for_clock"),
            "train_minutes": round((res.get("train_seconds") or 0) / 60), "vram_peak_gib": res.get("vram_peak_gib"),
            "checkpoints": [{"step": c["step"], "selection_key": list(round3_metrics.rank_key(c["panel"])), "panel": c["panel"],
                             **c.get("panel_parts", {})} for c in cks],
            "best_step": best["step"] if best else None,
            "best_key": list(round3_metrics.rank_key(best["panel"])) if best else None, "loss": res.get("loss", [])}


def pick_config(cands: dict[str, dict[str, Any]]) -> str:
    """The winning configuration: its best checkpoint's selection key, ties to the lower learning rate, then the smaller rank."""
    ok = {k: c for k, c in cands.items() if c["best_key"]}
    return min(ok, key=lambda k: (tuple(ok[k]["best_key"]), ok[k]["settings"]["lr"], ok[k]["settings"]["r"]))


def _best_card(c: dict[str, Any]) -> dict[str, Any]:
    return next(x for x in c["checkpoints"] if x["step"] == c["best_step"])["panel"]["overall"]["model"]


def seed_comparison(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Each seed at its best checkpoint, the mean, standard deviation and worst; the median run is the one kept."""
    cards = [(c, _best_card(c)) for c in runs]
    stat = lambda k, worst: {"mean": round(statistics.mean(x[k] for _, x in cards), 4),  # noqa: E731
                             "sd": round(statistics.pstdev(x[k] for _, x in cards), 4), "worst": round(worst(x[k] for _, x in cards), 4)}
    ranked = sorted(runs, key=lambda c: tuple(c["best_key"]))
    med = ranked[len(ranked) // 2]
    return {"seeds": [{"run": c["run"], "seed": c["settings"]["seed"], "best_step": c["best_step"], "brier": x["brier"],
                       "balanced_accuracy": x["balanced_accuracy"], "hold_recall": x["hold_recall"], "fail_recall": x["fail_recall"]}
                      for c, x in cards],
            "brier": stat("brier", max), "balanced_accuracy": stat("balanced_accuracy", min),
            "kept": {"run": med["run"], "step": med["best_step"], "why": "the median of the seeds by the selection rule, not the best"}}


# ── calibration (dev panel only, frozen before the audit) ──

def calibration(ps: list[float], ys: list[bool]) -> dict[str, Any]:
    """The P(hold) spread, then Platt (a + b * logit p) and the threshold that gives the best balanced accuracy, both fitted here."""
    logit = [math.log(max(1e-6, min(1 - 1e-6, p)) / (1 - max(1e-6, min(1 - 1e-6, p)))) for p in ps]
    a, b = second_opinion._platt(logit, [int(y) for y in ys])
    cal = [second_opinion._sigmoid(a + b * z) for z in logit]
    grid = [round(0.05 * i, 2) for i in range(2, 19)]
    bal = lambda t: round3_metrics._core([1.0 if p >= t else 0.0 for p in cal], ys)["balanced_accuracy"] or 0  # noqa: E731
    threshold = max(grid, key=lambda t: (bal(t), -abs(t - 0.5)))
    bins = [sum(1 for p in ps if i / 10 <= p < (i + 1) / 10 or (i == 9 and p == 1.0)) for i in range(10)]
    return {"fitted_on": "the dev panel (practice slice), frozen before the audit", "n": len(ps), "platt": [round(a, 6), round(b, 6)],
            "threshold": threshold, "raw_spread_10_bins": bins, "raw_said_hold_share": round(sum(p >= 0.5 for p in ps) / len(ps), 4),
            "panel_raw": round3_metrics.card(ps, ys, ["d"] * len(ys)), "panel_calibrated": round3_metrics.card(cal, ys, ["d"] * len(ys)),
            "panel_balanced_at_threshold": round(bal(threshold), 4)}


def apply_calibration(cal: dict[str, Any], p: float) -> float:
    a, b = cal["platt"]
    p = max(1e-6, min(1 - 1e-6, p))
    return second_opinion._sigmoid(a + b * math.log(p / (1 - p)))


def _preds(p: Path) -> dict[str, float]:
    return {d["id"]: d["p_hold"] for d in _rows(p)}


# ── the folder ──

def build(exp: Path, runs: Path, models: Path, winner: dict[str, Any] | None) -> dict[str, Any]:
    exp.mkdir(parents=True, exist_ok=True)
    data_a, data_b, data_c = models / "round3-data-A", models / "round3-data-B2", models / "round3-data-C"
    files = sorted([*data_a.glob("*.json*"), *data_b.glob("*.json*"), *data_c.glob("*.json*"), models / "panel-r3" / "panel.jsonl",
                    models / "panel-r3" / "audit_ids.txt", models / "setup-lessons-r2" / "lessons.jsonl", models / "panel-r3-work" / "pool.jsonl"])
    _write(exp / "dataset_hashes.json", {str(f.relative_to(models)).replace("\\", "/"): _sha(f) for f in files if f.exists()})
    a_all = _rows(data_a / "panel.jsonl") + _rows(data_a / "audit.jsonl")
    # the exact 620 manifest: the audit's 529 + the panel's 91 items drawn from it (the panel's 109 pool items are not in it)
    in_620 = {r["id"] for r in _rows(models / "panel-r3" / "panel.jsonl") if r["source"] == "audit"}
    in_620 |= set((models / "panel-r3" / "audit_ids.txt").read_text(encoding="utf-8").split())
    a_620 = [r for r in a_all if r["id"] in in_620]
    b_panel, b_audit, c_practice = _rows(data_b / "panel.jsonl"), _rows(data_b / "audit.jsonl"), _rows(data_c / "panel.jsonl")
    _write(exp / "baselines.json", {
        "label": "AI baselines (fixed readers, no model)", "manifest_620": baselines_620(a_620), "manifest_620_n": len(a_620),
        "panel_147_all": fixed(b_panel), "panel_natural_mix": fixed([r for r in b_panel if r.get("group") == "representative"]).get("overall"),
        "panel_hard": fixed([r for r in b_panel if r.get("group") != "representative"]).get("overall"), "audit_422": fixed(b_audit),
        "track_c_practice_564": fixed(c_practice),
        "note": "620 = the round-2 validation manifest (trades and touches); Track B reads its 422 trade items outside the panel"})
    cands = {f.name.split(".")[0]: candidate(_read(f)) for f in sorted(runs.glob("B2-run*.results.json")) + sorted(runs.glob("C-run*.results.json"))}
    for k, c in cands.items():
        _write(exp / "candidates" / f"{k}.json", c)
    _write(exp / "checkpoint_scores.json", {k: [{"step": x["step"], "selection_key": x["selection_key"], "model": x["panel"]["overall"]["model"],
                                                 "natural_mix": (x.get("natural_mix") or {}).get("model"),
                                                 "hard": (x.get("hard") or {}).get("model"), "vs_numeric": x.get("vs_numeric")}
                                                for x in c["checkpoints"]] for k, c in cands.items()})
    training = {k: {"settings": c["settings"], "minutes": c["train_minutes"], "vram_peak_gib": c["vram_peak_gib"],
                    "stopped_no_gain": c["stopped_no_gain"], "loss_diagnostic_only": c["loss"]} for k, c in cands.items()}
    if (runs / "A-explainer.results.json").exists():
        ra = _read(runs / "A-explainer.results.json")
        training["A-explainer"] = {"settings": ra["settings"], "minutes": round(ra["train_seconds"] / 60), "vram_peak_gib": ra.get("vram_peak_gib"),
                                   "loss_diagnostic_only": ra["loss"]}
    _write(exp / "training_metrics.json", training)
    b_cands = {k: c for k, c in cands.items() if k.startswith("B2-run") and not k.startswith("B2-runW")}
    config = pick_config(b_cands) if b_cands else None
    seeds = [cands[config]] + [cands[k] for k in sorted(cands) if k.startswith("B2-runW")] if config else []
    if len(seeds) > 1:
        _write(exp / "seed_comparison.json", {"configuration": config, **seed_comparison(seeds)})
    per_setup, per_example, rounds = {}, [], []
    gate_p = runs / "A-explainer.gate.json"
    if gate_p.exists():
        gate = _read(gate_p)
        _write(exp / "explainer_safety_300.json", {**{k: gate[k] for k in ("total", "per_setup", "gate", "automated_pass", "fails", "human_sample")},
                                                   "adapter": "A-explainer/step-50 (frozen: passed; see final_report)"})
        _write(exp / "hallucination_report.json", {"total": gate["total"], "misses": gate["misses"],
                                                   "counted_as_invented": "unsupported numbers + unsupported names + invalid fact ids"})
        answers = {d["id"]: d["content"] for d in _rows(runs / "A-explainer.answers.jsonl")}
        rounds.append(model_rounds.from_track_a(a_all, answers, gate, _read(runs / "A-explainer.results.json"), None, "round-3-explainer", 3))
    cal_p = runs / "B-winner.calibration.json"
    audit_p = runs / "B-winner.audit.json"
    if winner and cal_p.exists():
        _write(exp / "calibration_report.json", _read(cal_p))
    if winner and audit_p.exists():
        cal = _read(cal_p)
        audit = _read(audit_p)
        ap = _preds(runs / "B-winner.audit.jsonl")
        calp = {k: apply_calibration(cal, v) for k, v in ap.items()}
        cal_table = round3_metrics.table(b_audit, {"model": calp, **round3_metrics.fixed_readers(b_audit)})
        base_ck = next((c for c in _read(runs / "B2-runA.results.json")["checkpoints"] if c["step"] == 0), {})
        ok, why = round3_metrics.audit_pass(audit["table"]["overall"]["model"], audit["table"]["overall"]["numeric reader"])
        _write(exp / "audit_620.json", {"label": "PRACTICE audit: the 620 manifest was read in round 2, so it is not untouched",
                                        "winner": winner, "passes": ok, "why": why, "rule": RULES["audit_pass"], "raw": audit,
                                        "calibrated": cal_table, "threshold": cal["threshold"],
                                        "base_model": base_ck.get("audit"), "base_vs_numeric": base_ck.get("audit_vs_numeric")})
        per_setup["track_b_audit_raw"] = audit["table"]
        per_setup["track_b_audit_calibrated"] = cal_table
        rows_by = {r["id"]: r for r in b_audit}
        per_example += [{"track": "B", "set": "practice audit", "run": winner["run"], "step": winner["step"], "id": k, "p_hold": v,
                         "p_calibrated": round(calp[k], 4), "numeric_p": rows_by[k]["numeric_p"], "positive": rows_by[k]["positive"],
                         "setup": rows_by[k]["setup"], "date": rows_by[k]["date"]} for k, v in ap.items()]
        res = _read(runs / f"{winner['run']}.results.json")
        rounds.append(model_rounds.from_track_b(res, winner["step"], audit["table"], base_ck.get("audit"), "round-3-classifier", 4,
                                                f"{'passes' if ok else 'fails'} the audit rule on the practice audit: {why}. "
                                                "Research only, never production"))
    if winner:
        pp = _preds(runs / winner["run"] / f"panel.step-{winner['step']}.jsonl")
        rows_by = {r["id"]: r for r in b_panel}
        per_setup["track_b_panel"] = round3_metrics.table(b_panel, {"model": pp, **round3_metrics.fixed_readers(b_panel)}) if pp else None
        per_example += [{"track": "B", "set": "dev panel", "run": winner["run"], "step": winner["step"], "id": k, "p_hold": v,
                         "numeric_p": rows_by[k]["numeric_p"], "positive": rows_by[k]["positive"], "setup": rows_by[k]["setup"],
                         "group": rows_by[k].get("group"), "date": rows_by[k]["date"]} for k, v in pp.items()]
    c_runs = {k: c for k, c in cands.items() if k.startswith("C-run")}
    if c_runs:
        c_key, ck = next(iter(sorted(c_runs.items())))
        cp = _preds(runs / c_key / f"panel.step-{ck['best_step']}.jsonl") if ck["best_step"] else {}
        rows_by = {r["id"]: r for r in c_practice}
        per_setup["track_c_practice"] = next(x["panel"] for x in ck["checkpoints"] if x["step"] == ck["best_step"]) if ck["best_step"] else None
        per_example += [{"track": "C", "set": "practice alerts", "run": ck["run"], "step": ck["best_step"], "id": k, "p_hold": v,
                         "numeric_p": rows_by[k]["numeric_p"], "positive": rows_by[k]["positive"], "setup": rows_by[k]["setup"],
                         "date": rows_by[k]["date"]} for k, v in cp.items() if k in rows_by]
    _write(exp / "per_setup_metrics.json", per_setup)
    (exp / "per_example_predictions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in per_example), encoding="utf-8")
    locked = {}
    for name in ("B-winner.locked.json", "C-winner.locked.json"):
        if (runs / name).exists():
            locked[name.split(".")[0]] = _read(runs / name)
    if locked and not (exp / "locked_test.json").exists():
        _write(exp / "locked_test.json", {"label": "the single locked reads, after every choice was frozen", **locked})
    gate = _read(gate_p) if gate_p.exists() else None
    _write(exp / "safety_report.json", {
        "explainer_gate": {k: gate[k] for k in ("total", "automated_pass", "fails")} if gate else None,
        "outcome_in_input": {"A": False, "B": False, "C": False}, "one_label_per_set": {
            "B": _read(data_b / "data_manifest.json").get("label_definition"),
            "C": _read(data_c / "data_manifest.json").get("label_definition") if (data_c / "data_manifest.json").exists() else None},
        "holdouts": {"2024 trades": "read only by the locked step", "2024-04-30 on": "never read (one accidental glimpse of 2 rows by a "
                     "`head` at 19:00, unused; see final_report)", "6-13 Nov alerts": "dropped unparsed until the locked step"},
        "no_order_path": "nothing here reaches a gate, an approval, a size or an order"})
    manifest = {"label": "AI overnight experiment 15-16 Nov 2026 (T-3623 round 3), EXPERIMENTAL", "base_model": "Qwen/Qwen3-8B b968826d",
                "panel_manifest": _read(models / "panel-r3" / "manifest.json"), "track_a_data": _read(data_a / "data_manifest.json"),
                "track_b_data": _read(data_b / "data_manifest.json"),
                "track_c_data": _read(data_c / "data_manifest.json") if (data_c / "data_manifest.json").exists() else None,
                "fair_comparison": "same base, training manifest, batch 1 x accumulation 4, cosine schedule, warmup 20, dropout 0.05, "
                                   "no truncation; only the named variable changes; rank and alpha recorded per run",
                "rules_fixed_before_scoring": RULES, "winning_configuration": config, "winner": winner, "not_done": NOT_DONE,
                "small_data": SMALL_DATA_C}
    _write(exp / "experiment_manifest.json", manifest)
    _write(exp / "manifest.json", manifest)
    final = {"schema": model_rounds.EXPERIMENT, "label": "AI overnight experiment (EXPERIMENTAL)", "winning_configuration": config,
             "winner": winner, "explainer_gate": next((r["gate"] for r in rounds if r["track"] == "explainer"), None),
             "locked_read": bool(locked), "not_done": NOT_DONE, "small_data": SMALL_DATA_C, "rounds": rounds}
    _write(exp / "final_report.json", final)
    (exp / "final_report.md").write_text(report_md(final, exp), encoding="utf-8")
    round3_review.build(exp, models)   # T-3655: each round's outside-review figures, from the files above
    return {"candidates": sorted(cands), "configuration": config, "rounds": [r["id"] for r in rounds], "locked": bool(locked)}


def _pct(v: Any) -> str:
    return "not scored" if v is None else f"{round(100 * v)} %"


def report_md(final: dict[str, Any], exp: Path) -> str:
    """The night in plain words, from the folder's own files."""
    lines = ["# Overnight AI experiment, 15-16 Nov 2026 (T-3623 round 3)", "", "Label: AI, EXPERIMENTAL. Nothing here changes a gate, "
             "an approval, a size or an order.", ""]
    g = final.get("explainer_gate")
    lines += ["## Track A: the explainer (production track)", "", g["words"] if g else "Not scored.", ""]
    for r in final["rounds"]:
        o = r["scorecard"]["overall"]
        t, n, f = (o.get(k) or {} for k in ("tuned model", "numeric reader", "fails every time"))
        lines += [f"## {r['title']}", "", f"- Tested on: {r.get('test_set_words')}",
                  f"- Right: tuned {_pct(t.get('accuracy'))}, numeric reader {_pct(n.get('accuracy'))}, "
                  f"'fails' every time {_pct(f.get('accuracy'))}",
                  f"- Brier: tuned {t.get('brier')}, numeric reader {n.get('brier')}", f"- Verdict: {r.get('verdict_words')}", ""]
    seeds = exp / "seed_comparison.json"
    if seeds.exists():
        s = _read(seeds)
        lines += ["## Seeds", "", f"Brier mean {s['brier']['mean']}, sd {s['brier']['sd']}, worst {s['brier']['worst']}; "
                  f"kept {s['kept']['run']} step {s['kept']['step']} ({s['kept']['why']}).", ""]
    lines += ["## Track C (research only)", "", final["small_data"], "", "## Not done", ""] + [f"- {x}" for x in final["not_done"]]
    lines += ["", f"Locked reads done: {'yes' if final['locked_read'] else 'no'}.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    pc = sub.add_parser("pick-config")
    pc.add_argument("--runs", type=Path, required=True)
    pc.add_argument("--prefix", default="B2-run")
    ca = sub.add_parser("calibrate")
    ca.add_argument("--runs", type=Path, required=True)
    ca.add_argument("--run", required=True)
    ca.add_argument("--step", type=int, required=True)
    ca.add_argument("--panel", type=Path, required=True)
    b = sub.add_parser("build")
    b.add_argument("--exp", type=Path, required=True)
    b.add_argument("--runs", type=Path, required=True)
    b.add_argument("--models", type=Path, required=True)
    b.add_argument("--winner", help='JSON: {"run": "B2-runW1", "step": 200}')
    a = p.parse_args(argv)
    if a.cmd == "pick-config":
        cands = {f.name.split(".")[0]: candidate(_read(f)) for f in sorted(a.runs.glob(f"{a.prefix}*.results.json"))
                 if not f.name.startswith("B2-runW")}
        best = pick_config(cands)
        print(json.dumps({"configuration": best, "settings": cands[best]["settings"], "best_step": cands[best]["best_step"],
                          "keys": {k: c["best_key"] for k, c in cands.items()}}, indent=1))
        return 0
    if a.cmd == "calibrate":
        ps = _preds(a.runs / a.run / f"panel.step-{a.step}.jsonl")
        rows = {r["id"]: r for r in _rows(a.panel)}
        ids = sorted(ps)
        out = a.runs / "B-winner.calibration.json"
        if out.exists():
            print("refused: the calibration is frozen (written once)", file=sys.stderr)
            return 2
        _write(out, {"run": a.run, "step": a.step, **calibration([ps[i] for i in ids], [bool(rows[i]["positive"]) for i in ids])})
        print(out.read_text(encoding="utf-8")[:1500])
        return 0
    print(json.dumps(build(a.exp, a.runs, a.models, json.loads(a.winner) if a.winner else None), indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
