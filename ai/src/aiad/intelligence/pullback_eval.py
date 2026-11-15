"""Score the pullback read's prompt versions on the fixed test set (T-3623, owner 15 Nov 2026). Off-market only.

Each test-set touch (``pullback_testset``, development span, outcome known) runs through the real read path (``run_intelligence``,
a throwaway database, so the live model record is untouched), once per prompt version. Scored per version, on the same touches:
  * accuracy against the base rate: the AI's HOLDING / FAILING calls right, against saying FAILING every time on the same calls
    (``edge`` = the difference per call; the replay check is ``no_worse_than_base_rate``: edge at or above 0);
  * calibration: the call's confidence word read as a stated probability (``SAID``, a fixed reading, not the model's number),
    its Brier score against the set's base rate on the same calls, and the share held per call and word;
  * hallucination rate: answers rejected for a figure or a fact the evidence does not hold (pullback_store.HALLUCINATION_MARKS);
  * latency p50 / p90 in seconds, every run counted.
Promotion reads the VALIDATION split only; the held-back split is never scored here (``pullback_replay``
reads it once). The nightly run (``nightly``) scores the version in use and every other version, and a version replaces the one in use only when
it beats it (``pullback_prompts.beats``). The caller states the market is closed (the core job asks shared.session first).

    python -m aiad.intelligence.pullback_eval --off-market [--version v2] [--limit 20] [--split test]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiad.intelligence import pullback, pullback_prompts, pullback_store, pullback_testset
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.pullback_measure import percentile
from aiad.storage.db import connect, migrate

SAID = {("HOLDING", "high"): 0.85, ("HOLDING", "moderate"): 0.7, ("HOLDING", "low"): 0.55,
        ("FAILING", "low"): 0.45, ("FAILING", "moderate"): 0.3, ("FAILING", "high"): 0.15}
BUDGET_SECONDS = 120.0
Runner = Callable[..., Any]


def hallucinated(reason: str | None) -> bool:
    return any(mark in (reason or "") for mark in pullback_store.HALLUCINATION_MARKS)


def run_one(item: dict[str, Any], version: str, conn: sqlite3.Connection, run: Runner, clock: Callable[[], float]) -> dict[str, Any]:
    raw = pullback_testset.context_of(item)
    ctx = pullback.PullbackContext.model_validate(raw)
    started = clock()
    result = run(IntelligenceRequest(domain=pullback.DOMAIN, task=pullback.TASK, context=raw), conn,
                 prompt_version=version, deadline=time.monotonic() + BUDGET_SECONDS)
    outcome = pullback.outcome_of(result, ctx)
    verdict = pullback.verdict_of(ctx)
    return {"id": item["id"], "lane": item["lane"], "held": bool(item["outcome"]["held_day"]), "state": outcome["state"],
            "read": outcome.get("read"), "confidence": outcome.get("confidence"), "verdict": verdict["read"],
            "reason": outcome.get("reason"), "model": outcome.get("model"), "seconds": round(clock() - started, 2)}


def score(rows: list[dict[str, Any]], testset: str, version: str) -> dict[str, Any]:
    """One version's scores on its runs (see the module text). None where nothing was there to score."""
    answers = [r for r in rows if r["state"] in ("READY", "REJECTED")]
    ready = [r for r in rows if r["state"] == "READY"]
    called = [r for r in ready if r["read"] in ("HOLDING", "FAILING")]
    right = sum(1 for r in called if (r["read"] == "HOLDING") == r["held"])
    fails = sum(1 for r in called if not r["held"])
    base = sum(r["held"] for r in rows) / len(rows) if rows else None
    said = [(SAID.get((r["read"], r["confidence"]), 0.5), r["held"]) for r in called]
    brier = round(sum((p - h) ** 2 for p, h in said) / len(said), 4) if said else None
    brier_base = round(sum((base - h) ** 2 for _, h in said) / len(said), 4) if said and base is not None else None
    bands: dict[str, dict[str, Any]] = {}
    for r in called:
        band = bands.setdefault(f"{r['read']} {r['confidence']}", {"n": 0, "held": 0, "said": SAID.get((r["read"], r["confidence"]))})
        band["n"] += 1
        band["held"] += int(r["held"])
    verdict_called = [r for r in rows if r["verdict"] in ("HOLDING", "FAILING")]
    seconds = [r["seconds"] for r in rows]
    edge = round((right - fails) / len(called), 4) if called else None
    return {"version": version, "prompt_sha": pullback_prompts.prompt_sha(version), "testset": testset, "runs": len(rows),
            "model": next((r["model"] for r in rows if r.get("model")), None), "answered": len(ready), "rejected": len(answers) - len(ready),
            "not_available": len(rows) - len(answers), "called": len(called), "unclear": sum(1 for r in ready if r["read"] == "UNCLEAR"),
            "right": right, "fails_right": fails, "accuracy": round(right / len(called), 4) if called else None,
            "fails_accuracy": round(fails / len(called), 4) if called else None, "edge": edge,
            "no_worse_than_base_rate": None if edge is None else edge >= 0, "base_rate_held": None if base is None else round(base, 4),
            "brier": brier, "brier_base_rate": brier_base, "calibration": bands,
            "hallucinations": sum(1 for r in answers if hallucinated(r["reason"])),
            "hallucination_rate": round(sum(1 for r in answers if hallucinated(r["reason"])) / len(answers), 4) if answers else None,
            "verdict_right": sum(1 for r in verdict_called if (r["verdict"] == "HOLDING") == r["held"]), "verdict_called": len(verdict_called),
            "p50_seconds": percentile(seconds, 0.5), "p90_seconds": percentile(seconds, 0.9)}


def evaluate(version: str, items: list[dict[str, Any]], *, run: Runner, clock: Callable[[], float] = time.monotonic,
             database: Path | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run one version over ``items`` on a throwaway database and score it."""
    with tempfile.TemporaryDirectory() as folder:
        conn = connect(database or Path(folder) / "eval.sqlite3")
        migrate(conn)
        try:
            rows = [run_one(item, version, conn, run, clock) for item in items]
        finally:
            conn.close()
    return score(rows, pullback_testset.testset_sha(), version), rows


def nightly(conn: sqlite3.Connection, *, run: Runner, now: datetime | None = None, split: str = "validation", limit: int | None = None,
            versions: list[str] | None = None, clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Score the version in use and each other version; promote the best candidate that beats the one in use. Recorded."""
    now = now or datetime.now(UTC)
    items = pullback_testset.items(split)[:limit] if limit else pullback_testset.items(split)
    in_use = pullback_prompts.current(conn)
    names = [in_use] + [v for v in (versions or list(pullback_prompts.VERSIONS)) if v != in_use]
    scored = {v: evaluate(v, items, run=run, clock=clock)[0] for v in names}
    winners = [(scored[v]["edge"], v) for v in names[1:] if pullback_prompts.beats(scored[v], scored[in_use])[0]]
    best = max(winners)[1] if winners else None
    for v in names:
        ok, why = (True, "the version in use") if v == in_use else pullback_prompts.beats(scored[v], scored[in_use])
        decision = pullback_prompts.PROMOTED if v == best else pullback_prompts.SCORED if v == in_use else pullback_prompts.KEPT
        pullback_prompts.record_run(conn, v, scored[v], decision, why if v != best else f"replaces {in_use}: {why}", now)
    return {"split": split, "items": len(items), "in_use_before": in_use, "in_use": best or in_use, "scores": scored}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--off-market", action="store_true")
    parser.add_argument("--version", action="append", help="score only these versions (default: all)")
    parser.add_argument("--split", default="validation", choices=["validation"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--record", type=Path, help="the aiad database to record the runs in (default: report only)")
    args = parser.parse_args(argv)
    if not args.off_market:
        print("refused: state --off-market once you have checked the market is closed", file=sys.stderr)
        return 2
    from aiad.intelligence.runner import run_intelligence
    if args.record:
        conn = connect(args.record)
        migrate(conn)
        print(json.dumps(nightly(conn, run=run_intelligence, split=args.split, limit=args.limit, versions=args.version), indent=1))
        return 0
    items = pullback_testset.items(args.split)[:args.limit] if args.limit else pullback_testset.items(args.split)
    out = {v: evaluate(v, items, run=run_intelligence)[0] for v in (args.version or list(pullback_prompts.VERSIONS))}
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
