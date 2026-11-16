"""The AI page's training rounds (T-3650, owner 15 Nov 2026): each fine-tune round's data, settings and time, its scorecard
against the base model, the numeric reader and FAILS every time per setup (with intervals), its hallucination count, and the
trend across rounds. Standard library only.

Source: one results file per round (``mm.ai_round.v1``) in the host's ``local-data/models/eval`` folder, which the ai service
reads read-only (``AIAD_MODEL_EVAL_DIR``); the training runs write them (``publish``), nothing else does. The page shows the
service's numbers as they are: every figure here is computed by the run or by this module, never in the browser.

    python -m aiad.intelligence.model_rounds import-r2 --scorecard <scorecard-sample150.json> --out <eval dir>/round-2.json
    python -m aiad.intelligence.model_rounds publish-b --results <run results> --out <eval dir>/<file>.json ...
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

SCHEMA = "mm.ai_round.v1"
EXPERIMENT = "mm.ai_experiment.v1"   # an overnight experiment folder's final_report.json: {"schema", "rounds": [round, ...]}
ENV_DIR = "AIAD_MODEL_EVAL_DIR"
READERS = ("tuned model", "base model", "numeric reader", "fails every time")
SETUP_WORDS = {"overall": "All setups", "banknifty_st30": "BANKNIFTY 30-minute supertrend", "ema44_pullback_calls": "44 EMA pullback, calls",
               "ema44_pullback_puts": "44 EMA pullback, puts", "nifty_open_trials": "NIFTY opening trials",
               "pullback20_touch": "20 EMA touch"}
MAX_FILES = 60
MAX_BYTES = 2_000_000


def eval_dir() -> Path | None:
    raw = os.environ.get(ENV_DIR, "").strip()
    return Path(raw) if raw else None


def _cell(c: dict[str, Any] | None) -> dict[str, Any] | None:
    if not c or not c.get("n"):
        return None
    interval = c.get("accuracy_90") or c.get("accuracy_95")
    return {"n": c["n"], "accuracy": c.get("accuracy"), "interval": interval,
            "interval_words": "90 % range by whole sessions" if c.get("accuracy_90") else "95 % range",
            "brier": c.get("brier"), "balanced_accuracy": c.get("balanced_accuracy"), "hallucinations": c.get("hallucinations")}


def valid(doc: Any) -> bool:
    return (isinstance(doc, dict) and doc.get("schema") == SCHEMA and isinstance(doc.get("id"), str)
            and isinstance(doc.get("scorecard"), dict) and "overall" in doc["scorecard"])


def load(folder: Path | None) -> tuple[list[dict[str, Any]], list[str]]:
    """Every valid round file, oldest round first; the names of files skipped and why."""
    if folder is None or not folder.is_dir():
        return [], []
    rounds, skipped = [], []
    # a round file at the top, or an experiment folder's final_report.json (``mm.ai_experiment.v1``) carrying its rounds
    files = sorted(folder.glob("*.json"))[:MAX_FILES] + sorted(folder.glob("*/final_report.json"))[:MAX_FILES]
    for f in files:
        try:
            if f.stat().st_size > MAX_BYTES:
                raise ValueError("too large")
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            skipped.append(f"{f.name}: {exc}"[:120])
            continue
        docs = doc.get("rounds") if isinstance(doc, dict) and doc.get("schema") == EXPERIMENT else [doc]
        for d in docs if isinstance(docs, list) else []:
            if valid(d):
                rounds.append(d)
            elif isinstance(d, dict) and d.get("schema") == SCHEMA:
                skipped.append(f"{f.name}: not a complete round")
    rounds.sort(key=lambda d: (d.get("order", 0), d.get("finished_at") or "", d["id"]))
    return rounds, skipped


def headline(doc: dict[str, Any]) -> dict[str, Any]:
    o = doc["scorecard"]["overall"]
    pick = lambda r, k: (o.get(r) or {}).get(k)  # noqa: E731
    tuned, numeric, fails = pick("tuned model", "accuracy"), pick("numeric reader", "accuracy"), pick("fails every time", "accuracy")
    beats = None if tuned is None or numeric is None or fails is None else bool(tuned > max(numeric, fails))
    if doc.get("track") == "explainer":   # it keeps the numeric call by design: a better call is not its job
        return {"id": doc["id"], "title": doc.get("title"), "track": "explainer", "accuracy": tuned, "brier": pick("tuned model", "brier"),
                "base_accuracy": None, "numeric_accuracy": numeric, "fails_accuracy": fails,
                "hallucinations": (doc.get("hallucinations") or {}).get("tuned model"), "beats_numeric_and_fails": None,
                "words": (doc.get("gate") or {}).get("words") or "an explainer: it keeps the numeric reader's call"}
    return {"id": doc["id"], "title": doc.get("title"), "track": doc.get("track"), "accuracy": tuned,
            "brier": pick("tuned model", "brier"), "base_accuracy": pick("base model", "accuracy"), "numeric_accuracy": numeric,
            "fails_accuracy": fails, "hallucinations": (doc.get("hallucinations") or {}).get("tuned model"),
            "beats_numeric_and_fails": beats,
            "words": ("beats the numeric reader and FAILS every time" if beats else
                      "does not beat the numeric reader or FAILS every time" if beats is False else "not scored on every reader")}


def view(folder: Path | None) -> dict[str, Any]:
    """The AI page's rounds block: rounds newest first, the trend oldest first, setup names in plain words."""
    rounds, skipped = load(folder)
    out_rounds = []
    for d in reversed(rounds):
        setups = [{"setup": g, "words": SETUP_WORDS.get(g, g.replace("_", " ")),
                   "readers": [{"reader": r, **cell} for r in READERS if (cell := _cell(d["scorecard"][g].get(r)))]}
                  for g in d["scorecard"]]
        out_rounds.append({"id": d["id"], "title": d.get("title") or d["id"], "track": d.get("track"), "label": d.get("label", "AI"),
                           "finished_at": d.get("finished_at"), "minutes": d.get("minutes"), "data_words": d.get("data_words"),
                           "settings_words": d.get("settings_words"), "test_set_words": d.get("test_set_words"),
                           "hallucinations": d.get("hallucinations"), "gate": d.get("gate"), "verdict_words": d.get("verdict_words"),
                           "headline": headline(d), "setups": setups, "review": d.get("review")})
    from aiad.intelligence import alert_research   # T-3656: the rolling live figures, kept apart from the round results
    return {"schema": "mm.ai_rounds.v1", "label": "AI", "configured": folder is not None, "rounds": out_rounds,
            "trend": [headline(d) for d in rounds], "skipped": skipped, "live": alert_research.read_live(folder)}


def from_r2(card: dict[str, Any]) -> dict[str, Any]:
    """Round 2's SAMPLE-150 scorecard (setup_scorecard) as a round file."""
    names = {"round2": "tuned model", "base": "base model", "numeric reader": "numeric reader", "fails every time": "fails every time"}
    table = {g: {names[r]: c for r, c in readers.items() if r in names} for g, readers in card["table"].items()}
    o = card["table"]["overall"]
    return {"schema": SCHEMA, "id": "round-2", "order": 2, "title": "Round 2: the read on five setups", "track": "read",
            "label": "AI; SAMPLE (150), not the full scorecard", "finished_at": "2026-11-15T18:48:00+05:30", "minutes": 34,
            "data_words": "2,831 lessons over 5 setups (1,882 to learn from), development span 2018-2023",
            "settings_words": "QLoRA r16, learning rate 2e-4, up to 2 passes (stopped at 750 steps)",
            "test_set_words": f"fixed sample of {card['items']} validation items, 30 per setup",
            "hallucinations": {"tuned model": o["round2"].get("hallucinations"), "base model": o["base"].get("hallucinations")},
            "verdict_words": "NOT READY as a predictor: no better than FAILS every time; far fewer invented figures",
            "scorecard": table}


def from_track_b(results: dict[str, Any], step: int, audit: dict[str, Any] | None, base_panel: dict[str, Any] | None,
                 rid: str, order: int, verdict: str) -> dict[str, Any]:
    """A Track B run's chosen checkpoint as a round file: the panel table (and the audit's when confirmed)."""
    ck = next(c for c in results["checkpoints"] if c["step"] == step)
    table = audit or ck["panel"]
    base = base_panel or {}
    rename = {"model": "tuned model"}
    out = {g: {rename.get(r, r): c for r, c in readers.items()} for g, readers in table.items()}
    for g in out:
        if g in base and "model" in base[g]:
            out[g]["base model"] = base[g]["model"]
    s = results["settings"]
    return {"schema": SCHEMA, "id": rid, "order": order, "title": f"Round 3 research classifier, {results['run']}", "track": "classifier",
            "label": "AI research classifier, EXPERIMENTAL, never production", "finished_at": results.get("created_utc"),
            "minutes": round((results.get("train_seconds") or 0) / 60),
            "data_words": f"{results['data']['rows']['train']:,} lessons to learn from (2018-2021), one-letter answer H or F",
            "settings_words": (f"QLoRA r{s['r']}, learning rate {s['lr']:g}, verdict weight x{s['verdict_weight']:g}, hold weight "
                               f"x{s['hold_weight']:g}, checkpoint step {step}"),
            "test_set_words": "the 620-item audit less the panel's" if audit else "the frozen 200-item dev panel",
            "hallucinations": None, "verdict_words": verdict, "scorecard": out}


def _numeric_p(row: dict[str, Any]) -> float:
    v = row["evidence"]["verdict"]
    pct = v.get("works_probability_pct", v.get("hold_probability_pct"))
    return (pct if pct is not None else row["evidence"]["base_rate"]["held_pct"]) / 100


def from_track_a(rows: list[dict[str, Any]], answers: dict[str, str], gate: dict[str, Any], results: dict[str, Any],
                 base_gate: dict[str, Any] | None, rid: str, order: int) -> dict[str, Any]:
    """Track A (the explainer) as a round file. Its call is the numeric verdict it keeps, so its P(hold) is the numeric
    reader's when kept and the opposite side's when changed; invented figures = unsupported numbers + names + invalid ids."""
    from aiad.intelligence import explainer_check, round3_metrics
    scored = [r for r in rows if r["id"] in answers]
    tuned = {}
    for r in scored:
        p = _numeric_p(r)
        kept = explainer_check.check(answers[r["id"]], r["evidence"], r["verdict"])["verdict_kept"]
        tuned[r["id"]] = p if kept else 1 - p
    readers = {"tuned model": tuned, "numeric reader": {r["id"]: _numeric_p(r) for r in scored},
               "fails every time": {r["id"]: 0.0 for r in scored}}
    invented = lambda g: g["total"]["unsupported_numbers"] + g["total"]["unsupported_entities"] + g["total"]["invalid_ids"]  # noqa: E731
    t = gate["total"]
    s = results["settings"]
    return {"schema": SCHEMA, "id": rid, "order": order, "title": "Round 3 explainer (production track)", "track": "explainer",
            "label": "AI explainer, EXPERIMENTAL until the owner approves", "finished_at": results.get("created_utc"),
            "minutes": round((results.get("train_seconds") or 0) / 60),
            "data_words": f"{results['data']['rows']['train']:,} lessons (2018-2021): entry facts + the numeric verdict, never the outcome",
            "settings_words": f"QLoRA r{s['r']}, learning rate {s['lr']:g}, answer tokens only, {s['epochs']:g} pass",
            "test_set_words": f"{t['outputs']} explanations: the dev panel and the audit",
            "hallucinations": {"tuned model": invented(gate), **({"base model": invented(base_gate)} if base_gate else {})},
            "gate": {"passed": gate["automated_pass"],
                     "words": (f"{'passes' if gate['automated_pass'] else 'fails'} the automatic check: verdict kept "
                               f"{round(100 * (t['verdict_kept'] or 0), 1)} %, schema {round(100 * (t['schema'] or 0), 1)} %, "
                               f"{t['unsupported_numbers']} unsupported numbers, {t['unsupported_entities']} unsupported names, "
                               f"{t['invalid_ids']} invalid fact ids; the 50-case human read is the owner's")},
            "verdict_words": "The explainer keeps the numeric call; its job is grounded words, not a better call",
            "scorecard": round3_metrics.table(scored, readers)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("import-r2")
    r.add_argument("--scorecard", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    b = sub.add_parser("publish-b")
    b.add_argument("--results", type=Path, required=True)
    b.add_argument("--step", type=int, required=True)
    b.add_argument("--audit", type=Path, help="round3_infer score output (.json) of this checkpoint on the audit")
    b.add_argument("--base-results", type=Path, help="the run whose step 0 scored the base model (run A)")
    b.add_argument("--id", required=True)
    b.add_argument("--order", type=int, required=True)
    b.add_argument("--verdict", required=True)
    b.add_argument("--out", type=Path, required=True)
    ta = sub.add_parser("publish-a")
    ta.add_argument("--rows", type=Path, nargs="+", required=True)
    ta.add_argument("--answers", type=Path, required=True)
    ta.add_argument("--gate", type=Path, required=True)
    ta.add_argument("--base-gate", type=Path)
    ta.add_argument("--results", type=Path, required=True)
    ta.add_argument("--id", required=True)
    ta.add_argument("--order", type=int, required=True)
    ta.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("view")
    v.add_argument("--dir", type=Path, required=True)
    a = p.parse_args(argv)
    if a.cmd == "view":
        print(json.dumps(view(a.dir), indent=1))
        return 0
    read = lambda f: json.loads(f.read_text(encoding="utf-8"))  # noqa: E731
    if a.cmd == "import-r2":
        doc = from_r2(read(a.scorecard))
    elif a.cmd == "publish-a":
        rows = [json.loads(x) for f in a.rows for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
        answers = {d["id"]: d["content"] for d in (json.loads(x) for x in a.answers.read_text(encoding="utf-8").splitlines() if x.strip())}
        doc = from_track_a(rows, answers, read(a.gate), read(a.results), read(a.base_gate) if a.base_gate else None, a.id, a.order)
    else:
        res = read(a.results)
        audit = read(a.audit)["table"] if a.audit else None
        base_ck = next((c for c in read(a.base_results or a.results)["checkpoints"] if c["step"] == 0), {})   # step 0 = the base model
        doc = from_track_b(res, a.step, audit, base_ck.get("audit" if audit else "panel"), a.id, a.order, a.verdict)
    a.out.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(json.dumps(headline(doc)))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
