"""LoRA fine-tune pipeline for the pullback read (T-3623, owner 15 Nov 2026: allowed; off-market only, development data only).

Data: the fixed test set's splits (``pullback_testset``), by year so no session is in two of them: ``train`` 2018-2021,
``validation`` 2022-2023 (stops training and decides every promotion), ``held_back`` 2024 (untouched: never trained on, never
used to stop training or to promote; read once at the final comparison). Each example is the read's own prompt (the version in
use) and a TARGET answer templated from the facts and the known outcome: the call is what happened (HOLDING when the line held the
day, else FAILING), confidence low, and one or two reasons that restate only figures of the facts they cite, so every target
passes the same grounding checks as a live answer (``pullback.check_answer``). The target is ours, labelled so.

Ship rule: the tuned model is used only if it beats the prompt version in use on the validation split AND on hallucinations
(``ship_decision``, the same ``pullback_prompts.beats``). The base model stays installed for rollback.

This module prepares and checks the data and writes the training plan (``--dry-run``: a small slice, no GPU). The full training
needs a GPU training stack (torch, peft, transformers) and the base model's full weights, which Ollama's 4-bit build is not;
``requirements`` says what is missing. The caller states the market is closed, and the night job runs it only off-market.

    python -m aiad.intelligence.pullback_lora --off-market --dry-run --out <folder> [--limit 8]
    python -m aiad.intelligence.pullback_lora --off-market --export --out <folder>   # the training data (pullback_lora_train)
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from aiad.intelligence import pullback, pullback_prompts, pullback_testset, text

TRAIN, VALIDATION, HELD_BACK = "train", "validation", "held_back"
PLAN = {"base_model": "Qwen/Qwen3-8B (full weights; the Ollama qwen3:8b build is 4-bit GGUF and cannot be trained)",
        "method": "QLoRA, 4-bit base, LoRA r 16, alpha 32, dropout 0.05, attention and MLP projections",
        "epochs": 2, "learning_rate": 2e-4, "batch": 4, "max_length": 3072,
        "stop": "best validation loss (validation split only; held_back never read in training)",
        "export": "merge to GGUF Q4_K_M as a NEW Ollama model name; qwen3:8b stays for rollback",
        "when": "off-market night job only; never 08:15-15:45 IST on a trading day"}
NEEDS = ("torch", "peft", "transformers", "bitsandbytes")


def target(item: dict[str, Any], ctx: pullback.PullbackContext) -> dict[str, Any]:
    """The templated answer: the known outcome as the call, reasons that restate cited figures only."""
    v = pullback.verdict_of(ctx)
    lines = []
    if v.get("probability_pct") is not None and v.get("base_rate_pct") is not None:
        lines.append({"text": f"The numbers give {v['probability_pct']} % holding against {v['base_rate_pct']} % for every touch.",
                      "cites": ["verdict", "base_rate"]})
    elif v.get("base_rate_pct") is not None:
        lines.append({"text": f"Touches like this held {v['base_rate_pct']} % of the time.", "cites": ["base_rate"]})
    left = (ctx.facts.get("time_left") or {}).get("session_minutes_left")
    if left is not None:
        lines.append({"text": f"{left} minutes are left in the session.", "cites": ["time_left"]})
    if not lines:
        lines.append({"text": "Nothing in the facts sets this touch apart from the base rate.", "cites": ["verdict"]})
    return {"read": "HOLDING" if item["outcome"]["held_day"] else "FAILING", "confidence": "low", "why": lines, "add_lots": 0}


def example(item: dict[str, Any], version: str) -> dict[str, Any]:
    ctx = pullback.PullbackContext.model_validate(pullback_testset.context_of(item))
    answer = target(item, ctx)
    errors = pullback.check_answer(answer, ctx)
    prompt = text.build_prompt(pullback.text_context(ctx, pullback_prompts.spec(version)))
    return {"id": item["id"], "split": item["split"], "date": item["date"], "label": "TARGET templated from facts and the known outcome",
            "messages": [{"role": "user", "content": prompt}, {"role": "assistant", "content": json.dumps(answer)}], "errors": errors}


def disjoint(by_split: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Problems: a session in two splits, or a split's dates out of their years (train before validation before holdout)."""
    problems = []
    days = {s: {date.fromisoformat(e["date"]) for e in rows} for s, rows in by_split.items()}
    order = [TRAIN, VALIDATION, HELD_BACK]
    for a, b in zip(order, order[1:]):
        if days.get(a) and days.get(b) and max(days[a]) >= min(days[b]):
            problems.append(f"{a} reaches {max(days[a])}, on or after {b}'s first session {min(days[b])}")
    return problems


def requirements() -> dict[str, Any]:
    missing = [m for m in NEEDS if importlib.util.find_spec(m) is None]
    return {"missing_packages": missing, "ready": not missing,
            "base_weights": "not on this machine: the full Qwen3-8B weights (about 16 GB) need the owner's go-ahead to download"}


def dry_run(out: Path, *, limit: int = 8, version: str = pullback_prompts.FIRST) -> dict[str, Any]:
    """A small slice of each training split prepared and checked; nothing is trained."""
    out.mkdir(parents=True, exist_ok=True)
    by_split = {s: [example(i, version) for i in pullback_testset.items(s)[:limit]] for s in (TRAIN, VALIDATION)}
    for split, rows in by_split.items():
        (out / f"{split}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    bad = [f"{r['id']}: {'; '.join(r['errors'])}" for rows in by_split.values() for r in rows if r["errors"]]
    problems = disjoint({**by_split, HELD_BACK: [{"date": i["date"]} for i in pullback_testset.items(HELD_BACK)]})
    report = {"slice": {s: len(r) for s, r in by_split.items()}, "targets_failing_checks": bad, "split_problems": problems,
              "data_ok": not bad and not problems, "plan": PLAN, "requirements": requirements(), "trained": False}
    (out / "plan.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def export(out: Path, *, version: str = pullback_prompts.FIRST) -> dict[str, Any]:
    """Every train and validation example for the training run (``pullback_lora_train``); the held-back split is never written.
    Refused (ValueError) when a target fails its own checks or the splits overlap, so nothing bad reaches a training run."""
    out.mkdir(parents=True, exist_ok=True)
    by_split = {s: [example(i, version) for i in pullback_testset.items(s)] for s in (TRAIN, VALIDATION)}
    bad = [f"{r['id']}: {'; '.join(r['errors'])}" for rows in by_split.values() for r in rows if r["errors"]]
    problems = disjoint({**by_split, HELD_BACK: [{"date": i["date"]} for i in pullback_testset.items(HELD_BACK)]})
    if bad or problems:
        raise ValueError("; ".join(bad + problems)[:2000])
    for split, rows in by_split.items():
        (out / f"{split}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    manifest = {"label": "TARGET templated from facts and the known outcome", "prompt_version": version,
                "prompt_sha": pullback_prompts.prompt_sha(version), "testset": pullback_testset.testset_sha(),
                "rows": {s: len(r) for s, r in by_split.items()}, "held_back_written": False, "plan": PLAN}
    (out / "data_manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def ship_decision(tuned: dict[str, Any], prompt_in_use: dict[str, Any]) -> tuple[bool, str]:
    """The tuned model ships only if it beats the prompt version in use on the same test set and on hallucinations."""
    return pullback_prompts.beats(tuned, prompt_in_use)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--off-market", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--export", action="store_true", help="write every train + validation example (never held-back)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args(argv)
    if not args.off_market:
        print("refused: state --off-market once you have checked the market is closed", file=sys.stderr)
        return 2
    if args.export:
        print(json.dumps(export(args.out), indent=1))
        return 0
    if not args.dry_run:
        need = requirements()
        print(json.dumps({"refused": "full training is not set up on this machine", **need}), file=sys.stderr)
        return 3
    print(json.dumps(dry_run(args.out, limit=args.limit), indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
