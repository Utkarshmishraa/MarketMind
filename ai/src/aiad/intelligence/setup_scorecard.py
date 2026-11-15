"""Scorecard of the read on the round-2 lessons (T-3623, owner 15 Nov 2026): base model vs tuned adapters vs the numbers.

Items: one split's trade lessons (``setup_lessons`` / ``setup_read``) and round 1's pullback touches of the same split
(``pullback_testset``, its own prompt v1 and checks). Every language-model reader is asked the same way, through an
Ollama-shaped endpoint (``pullback_lora_serve`` on 11436 serves the base model and each adapter on the same nf4 base):
``/api/chat``, one user turn, ``think`` false, temperature 0, the prompt's own token cap; one attempt, no repair, so every
reader is scored on its first answer. An answer stands only when it parses and passes the read's checks (shape, forbidden
words, numeric grounding, cited facts); a rejection for a figure or fact the evidence does not hold is a hallucination.

Readers scored side by side, HOLDING / WORKS the positive class: each model run (``run``), the numeric reader (the pullback
read's verdict: the numeric model for a stock, the base rate for an index; a trade setup's own train base rate, it has no
model), the base rate (the train share as a constant), and FAILS every time. Per setup and overall: accuracy over all items
(an unanswered or UNCLEAR item counted as FAILS) with a 90 % interval by whole sessions, Brier (a model's confidence word
read as ``pullback_eval.SAID``), coverage, hallucinations, and the difference to the base model with its 90 % interval.

Win rule, fixed before any score was read: a tuned model beats the base model on validation when its all-item accuracy is
higher, its Brier is not worse and it has no more hallucinations. The held-back split is read once per reader
(``--split held_back`` refuses a second read and any reader without a recorded validation win).

    python -m aiad.intelligence.setup_scorecard --off-market run --reader <name> --endpoint <url> --model <tag> --lessons <file> --out <dir>
    python -m aiad.intelligence.setup_scorecard --off-market report --lessons <file> --out <dir> [--base-reader <name>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from aiad.intelligence import pullback, pullback_eval, pullback_prompts, pullback_replay, pullback_store, pullback_testset
from aiad.intelligence import setup_lessons, setup_read, text

POSITIVE = {"HOLDING": "HOLDING", "WORKS": "HOLDING", "FAILING": "FAILING", "FAILS": "FAILING"}
PULLBACK = "pullback20_touch"
HELD_BACK_MARK = "held_back_read.json"
TIMEOUT_SECONDS = 180
SAMPLE_SEED = 3623


def items(lessons: list[dict[str, Any]], split: str) -> list[dict[str, Any]]:
    """One record per item: what is asked, how its answer is checked, and its known outcome (never shown to a reader)."""
    base = setup_read.base_rates(lessons)
    out = []
    for r in lessons:
        if r["split"] == split:
            facts = setup_read.facts_of(r, base[r["setup"]])
            ctx = text.TextContext(purpose="setup_read", prompt=setup_read.INSTRUCTIONS, evidence=facts, format="json",
                                   max_tokens=setup_read.MAX_TOKENS)
            p = base[r["setup"]]["p"]
            out.append({"id": r["id"], "setup": r["setup"], "date": r["date"], "positive": bool(r["outcome"]["works"]), "text": ctx,
                        "check": (lambda v, f=facts: setup_read.check(v, f)), "numeric": ("HOLDING" if p >= 0.5 else "FAILING", p),
                        "base_rate": p})
    train_p = pullback_replay.train_base_rate()
    spec = pullback_prompts.spec(pullback_prompts.FIRST)
    for i in pullback_testset.items(split):
        ctx = pullback.PullbackContext.model_validate(pullback_testset.context_of(i))
        v = pullback.verdict_of(ctx)
        p = v["probability"] if v.get("probability") is not None else v.get("base_rate")
        out.append({"id": i["id"], "setup": PULLBACK, "date": i["date"], "positive": bool(i["outcome"]["held_day"]),
                    "text": pullback.text_context(ctx, spec), "check": (lambda val, c=ctx: pullback.check_answer(val, c)),
                    "numeric": (v["read"] if v["read"] in ("HOLDING", "FAILING") else None, p), "base_rate": train_p})
    return out


def sample(rows: list[dict[str, Any]], n: int, seed: int = SAMPLE_SEED) -> list[dict[str, Any]]:
    """A fixed stratified sample: an equal share of ``n`` per setup, each setup's items ordered by sha256(seed:id)."""
    setups = sorted({i["setup"] for i in rows})
    share = n // len(setups)
    key = lambda i: hashlib.sha256(f"{seed}:{i['id']}".encode()).hexdigest()   # noqa: E731
    return [i for s in setups for i in sorted((i for i in rows if i["setup"] == s), key=key)[:share]]


def ask(endpoint: str, model: str, ctx: text.TextContext) -> str:
    body = {"model": model, "messages": [{"role": "user", "content": text.build_prompt(ctx)}], "stream": False, "think": False,
            "options": {"temperature": 0, "num_predict": ctx.max_tokens}}
    req = urllib.request.Request(endpoint.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:   # noqa: S310 (a loopback evaluation endpoint)
        return json.loads(resp.read())["message"]["content"]


def judge(item: dict[str, Any], content: str) -> dict[str, Any]:
    value, _, errors = text.validate(content, item["text"])
    if value is not None:
        errors = item["check"](value["json"])
    answer = value["json"] if value is not None and isinstance(value["json"], dict) else {}
    reason = "; ".join(errors)
    return {"state": "REJECTED" if errors else "READY", "read": answer.get("read"), "confidence": answer.get("confidence"),
            "reason": reason[:400] or None, "hallucinated": any(m in reason for m in pullback_store.HALLUCINATION_MARKS)}


def run(rows: list[dict[str, Any]], out_file: Path, asker: Callable[[text.TextContext], str],
        clock: Callable[[], float] = time.monotonic) -> list[dict[str, Any]]:
    """Ask every item once; one JSON line per answer, appended as it comes, so a stopped run resumes where it stopped."""
    done = {json.loads(line)["id"] for line in out_file.read_text(encoding="utf-8").splitlines() if line.strip()} if out_file.exists() else set()
    with out_file.open("a", encoding="utf-8") as f:
        for item in rows:
            if item["id"] in done:
                continue
            started = clock()
            try:
                result = judge(item, asker(item["text"]))
            except (OSError, ValueError, KeyError) as exc:   # recorded as not answered, never dropped
                result = {"state": "NOT_AVAILABLE", "read": None, "confidence": None, "reason": f"{type(exc).__name__}: {exc}"[:200],
                          "hallucinated": False}
            f.write(json.dumps({"id": item["id"], "setup": item["setup"], **result, "seconds": round(clock() - started, 2)}) + "\n")
            f.flush()
    return [json.loads(line) for line in out_file.read_text(encoding="utf-8").splitlines() if line.strip()]


def calls_of(runs: dict[str, dict[str, Any]], rows: list[dict[str, Any]]) -> list[tuple[str | None, float | None]]:
    out = []
    for item in rows:
        r = runs.get(item["id"]) or {}
        call = POSITIVE.get(r.get("read") or "") if r.get("state") == "READY" else None
        out.append((call, pullback_eval.SAID.get((call, r.get("confidence"))) if call else None))
    return out


def card(calls: list, rows: list[dict[str, Any]], against: list | None, runs: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    held = [i["positive"] for i in rows]
    days = [i["date"] for i in rows]
    m = pullback_replay.metrics(calls, held)
    boot = pullback_replay.bootstrap(calls, held, days, against)
    out = {"n": m["n"], "accuracy": m["accuracy_all"], "accuracy_90": boot["accuracy_all_90"], "brier": m["brier"],
           "coverage": m["coverage"], "precision": m["precision"], "recall": m["recall"]}
    if against is not None:
        out["vs_base_model_90"] = boot["vs_majority_90"]
    if runs is not None:
        mine = [runs.get(i["id"]) or {} for i in rows]
        out.update(hallucinations=sum(1 for r in mine if r.get("hallucinated")), rejected=sum(1 for r in mine if r.get("state") == "REJECTED"),
                   not_available=sum(1 for r in mine if r.get("state") in (None, "NOT_AVAILABLE")),
                   p50_seconds=sorted(r.get("seconds", 0) for r in mine)[len(mine) // 2] if mine else None)
    return out


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def report(lessons: list[dict[str, Any]], out: Path, split: str, base_reader: str | None, n: int | None = None,
           seed: int = SAMPLE_SEED) -> dict[str, Any]:
    """Every reader on every group it answered in full; a reader that answered only part of a group is not scored there.
    ``n``: the fixed stratified sample only (``sample``), labelled SAMPLE."""
    rows = sample(items(lessons, split), n, seed) if n else items(lessons, split)
    files = sorted(out.glob(f"*.{split}.jsonl"))
    model_runs = {f.name.split(".")[0]: {json.loads(line)["id"]: json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()}
                  for f in files}
    setups = sorted({i["setup"] for i in rows})
    groups = {"overall": rows, **{s: [i for i in rows if i["setup"] == s] for s in setups}}
    table: dict[str, dict[str, Any]] = {}
    for g, mine in groups.items():
        base_runs = model_runs.get(_slug(base_reader)) if base_reader else None
        base_calls = calls_of(base_runs, mine) if base_runs and all(i["id"] in base_runs for i in mine) else None
        table[g] = {
            "fails every time": card([("FAILING", 0.0)] * len(mine), mine, None, None),
            "base rate": card([("HOLDING" if i["base_rate"] >= 0.5 else "FAILING", i["base_rate"]) for i in mine], mine, base_calls, None),
            "numeric reader": card([i["numeric"] for i in mine], mine, base_calls, None),
            **{name: card(calls_of(runs, mine), mine, base_calls, runs) for name, runs in model_runs.items()
               if all(i["id"] in runs for i in mine)}}
    return {"label": f"AI; SAMPLE ({len(rows)}), not the full scorecard" if n else "AI", "sample_seed": seed if n else None,
            "sample_ids": [i["id"] for i in rows] if n else None, "split": split, "lessons": setup_lessons.fingerprint(lessons), "pullback_testset": pullback_testset.testset_sha(),
            "items": len(rows), "per_setup_items": {s: len(groups[s]) for s in setups}, "base_reader": base_reader, "table": table}


def beats(tuned: dict[str, Any], base: dict[str, Any]) -> tuple[bool, str]:
    """The fixed win rule (module text) on two overall cards."""
    if tuned["accuracy"] <= base["accuracy"]:
        return False, f"accuracy {tuned['accuracy']} not above {base['accuracy']}"
    if tuned["brier"] is not None and base["brier"] is not None and tuned["brier"] > base["brier"]:
        return False, f"Brier {tuned['brier']} worse than {base['brier']}"
    if tuned.get("hallucinations", 0) > base.get("hallucinations", 0):
        return False, f"hallucinations {tuned['hallucinations']} above {base['hallucinations']}"
    return True, "higher accuracy, Brier not worse, no more hallucinations"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--off-market", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--reader", required=True)
    r.add_argument("--endpoint", required=True)
    r.add_argument("--model", required=True)
    r.add_argument("--limit", type=int)
    for q in (r, sub.add_parser("report")):
        q.add_argument("--lessons", type=Path, required=True)
        q.add_argument("--out", type=Path, required=True)
        q.add_argument("--split", default="validation", choices=["validation", "held_back"])
        q.add_argument("--base-reader")
        q.add_argument("--sample", type=int, help="the fixed stratified sample of this many items, an equal share per setup")
        q.add_argument("--seed", type=int, default=SAMPLE_SEED)
    r.add_argument("--setups", help="comma list: ask only these setups' items")
    a = p.parse_args(argv)
    if not a.off_market:
        print("refused: state --off-market once you have checked the market is closed", file=sys.stderr)
        return 2
    lessons = setup_lessons.read(a.lessons)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.cmd == "report":
        print(json.dumps(report(lessons, a.out, a.split, a.base_reader, a.sample, a.seed), indent=1))
        return 0
    if a.split == "held_back":
        mark = a.out / HELD_BACK_MARK
        marks = json.loads(mark.read_text()) if mark.exists() else {}
        val = report(lessons, a.out, "validation", a.base_reader)["table"]["overall"]
        if not a.base_reader or _slug(a.reader) not in val or _slug(a.base_reader) not in val:
            print("refused: the held-back split needs this reader's and the base reader's validation runs", file=sys.stderr)
            return 3
        ok, why = beats(val[_slug(a.reader)], val[_slug(a.base_reader)])
        if not ok or (_slug(a.reader) in marks and marks[_slug(a.reader)].get("finished")):
            print(f"refused: {'no validation win: ' + why if not ok else 'the held-back split was already read for this reader'}", file=sys.stderr)
            return 3
        marks[_slug(a.reader)] = {"why": why, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        mark.write_text(json.dumps(marks, indent=1))
    rows = sample(items(lessons, a.split), a.sample, a.seed) if a.sample else items(lessons, a.split)
    rows = [i for i in rows if not a.setups or i["setup"] in a.setups.split(",")]
    rows = rows[: a.limit] if a.limit else rows
    runs = run(rows, a.out / f"{_slug(a.reader)}.{a.split}.jsonl", lambda ctx: ask(a.endpoint, a.model, ctx))
    if a.split == "held_back":
        marks[_slug(a.reader)]["finished"] = len(runs) >= len(rows)
        (a.out / HELD_BACK_MARK).write_text(json.dumps(marks, indent=1))
    print(json.dumps({"reader": a.reader, "split": a.split, "answered": len(runs),
                      "p50_seconds": sorted(x["seconds"] for x in runs)[len(runs) // 2] if runs else None}))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
