"""Replay check of the pullback read against the base rate (T-3623, owner 15 Nov 2026). Off-market only.

On one split's touches, side by side: the base rate (the train split's held share as a constant probability), the majority class
(FAILING every time), the deterministic numeric verdict (pullback_verdict: the numeric model for a stock, the base rate for an
index), Qwen with the prompt in use, Qwen with the best other prompt, and later a tuned model. HOLDING is the positive class.
Per reader: coverage (share of touches it called HOLDING or FAILING), precision, recall, F1, FPR, accuracy on its calls, accuracy
over ALL touches with an uncalled touch counted as FAILING (the majority fallback), Brier and ECE (10 bands) on its calls, and
90 % bootstrap intervals by SESSION (whole days resampled, since touches of one day move together).

Non-inferiority, fixed here before the held-back split is read: a reader is no worse than the majority class when the lower end of
the 90 % interval of (its all-touch accuracy - the majority's) is above -NI_MARGIN. The held-back split is read ONCE
(``held_back_once``): a second read for the same set is refused, and the read is recorded.

    python -m aiad.intelligence.pullback_replay --off-market --split validation [--limit 40] [--endpoint http://127.0.0.1:11435]
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from aiad.intelligence import pullback, pullback_eval, pullback_prompts, pullback_testset

NI_MARGIN = 0.05
DRAWS = 1000
SEED = 3623
HELD_BACK = "HELD_BACK_READ"


def readers_fixed(items: list[dict[str, Any]], base: float) -> dict[str, list[tuple[str | None, float | None]]]:
    out: dict[str, list[tuple[str | None, float | None]]] = {"base rate": [], "majority class": [], "numeric verdict": []}
    for item in items:
        v = pullback.verdict_of(pullback.PullbackContext.model_validate(pullback_testset.context_of(item)))
        out["base rate"].append(("HOLDING" if base >= 0.5 else "FAILING", base))
        out["majority class"].append(("FAILING", 0.0))
        p = v["probability"] if v.get("probability") is not None else v.get("base_rate")
        out["numeric verdict"].append((v["read"] if v["read"] in ("HOLDING", "FAILING") else None, p))
    return out


def from_runs(rows: list[dict[str, Any]]) -> list[tuple[str | None, float | None]]:
    return [((r["read"], pullback_eval.SAID.get((r["read"], r["confidence"]))) if r["state"] == "READY" and r["read"] in ("HOLDING", "FAILING")
             else (None, None)) for r in rows]


def _ece(pairs: list[tuple[float, bool]], bands: int = 10) -> float | None:
    if not pairs:
        return None
    total = 0.0
    for b in range(bands):
        mine = [(p, h) for p, h in pairs if min(int(p * bands), bands - 1) == b]
        if mine:
            total += len(mine) / len(pairs) * abs(sum(p for p, _ in mine) / len(mine) - sum(h for _, h in mine) / len(mine))
    return round(total, 4)


def metrics(calls: list[tuple[str | None, float | None]], held: list[bool]) -> dict[str, Any]:
    called = [(c, p, h) for (c, p), h in zip(calls, held) if c in ("HOLDING", "FAILING")]
    tp = sum(1 for c, _, h in called if c == "HOLDING" and h)
    fp = sum(1 for c, _, h in called if c == "HOLDING" and not h)
    fn = sum(1 for c, _, h in called if c == "FAILING" and h)
    tn = sum(1 for c, _, h in called if c == "FAILING" and not h)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    scored = [(p, h) for _, p, h in called if p is not None]
    all_right = sum(1 for (c, _), h in zip(calls, held) if ((c or "FAILING") == "HOLDING") == h)
    r = lambda x: None if x is None else round(x, 4)   # noqa: E731
    return {"n": len(held), "coverage": r(len(called) / len(held)) if held else None, "precision": r(precision), "recall": r(recall),
            "f1": r(2 * precision * recall / (precision + recall)) if precision and recall else (0.0 if precision == 0 or recall == 0 else None),
            "fpr": r(fp / (fp + tn)) if fp + tn else None, "accuracy_called": r((tp + tn) / len(called)) if called else None,
            "accuracy_all": r(all_right / len(held)) if held else None,
            "brier": r(sum((p - h) ** 2 for p, h in scored) / len(scored)) if scored else None, "ece": _ece(scored)}


def bootstrap(calls: list, held: list[bool], days: list[str], against: list | None = None, seed: int = SEED) -> dict[str, Any]:
    """90 % intervals of all-touch accuracy and Brier (and of the accuracy difference to ``against``), resampling whole sessions."""
    rng = random.Random(seed)
    groups: dict[str, list[int]] = {}
    for k, d in enumerate(days):
        groups.setdefault(d, []).append(k)
    keys = sorted(groups)
    acc, brier, diff = [], [], []
    for _ in range(DRAWS):
        pick = [k for d in (rng.choice(keys) for _ in keys) for k in groups[d]]
        m = metrics([calls[k] for k in pick], [held[k] for k in pick])
        acc.append(m["accuracy_all"])
        if m["brier"] is not None:
            brier.append(m["brier"])
        if against is not None:
            diff.append(m["accuracy_all"] - metrics([against[k] for k in pick], [held[k] for k in pick])["accuracy_all"])
    q = lambda v: [round(sorted(v)[int(0.05 * len(v))], 4), round(sorted(v)[int(0.95 * len(v)) - 1], 4)] if v else None   # noqa: E731
    out = {"accuracy_all_90": q(acc), "brier_90": q(brier)}
    if against is not None:
        out["vs_majority_90"] = q(diff)
        out["non_inferior"] = None if not diff else q(diff)[0] > -NI_MARGIN
    return out


def compare(items: list[dict[str, Any]], qwen: dict[str, list], base: float) -> dict[str, Any]:
    held = [bool(i["outcome"]["held_day"]) for i in items]
    days = [i["date"] for i in items]
    readers = {**readers_fixed(items, base), **qwen}
    majority = readers["majority class"]
    return {name: {**metrics(calls, held), **bootstrap(calls, held, days, majority)} for name, calls in readers.items()}


def train_base_rate() -> float:
    rows = pullback_testset.items("train")
    return sum(r["outcome"]["held_day"] for r in rows) / len(rows)


def replay(split: str, *, run: Callable[..., Any], conn: sqlite3.Connection, limit: int | None = None) -> dict[str, Any]:
    items = pullback_testset.items(split)[:limit] if limit else pullback_testset.items(split)
    in_use = pullback_prompts.current(conn)
    others = [v for v in pullback_prompts.VERSIONS if v != in_use]
    qwen: dict[str, list] = {}
    scores: dict[str, dict[str, Any]] = {}
    for label, version in [(f"Qwen, prompt in use ({in_use})", in_use)] + [(f"Qwen, prompt {v}", v) for v in others]:
        scores[label], runs = pullback_eval.evaluate(version, items, run=run)
        qwen[label] = from_runs(runs)
    return {"label": "AI", "split": split, "items": len(items), "testset": pullback_testset.testset_sha(), "ni_margin": NI_MARGIN,
            "train_base_rate": round(train_base_rate(), 4), "readers": compare(items, qwen, train_base_rate()), "scores": scores}


def held_back_once(conn: sqlite3.Connection, *, run: Callable[..., Any], now: datetime | None = None) -> dict[str, Any]:
    """The one read of the held-back split for this set: refused when it was read before; recorded with its result."""
    sha = pullback_testset.testset_sha()
    if conn.execute("SELECT 1 FROM pullback_prompt_runs WHERE decision=? AND testset_sha=?", (HELD_BACK, sha)).fetchone():
        raise PermissionError(f"the held-back split of test set {sha} was already read once")
    out = replay("held_back", run=run, conn=conn)
    pullback_prompts.record_run(conn, pullback_prompts.current(conn), {"testset": sha, "held_back": out}, HELD_BACK,
                                "the one read of the held-back split", now or datetime.now(UTC))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--off-market", action="store_true")
    parser.add_argument("--split", default="validation", choices=["validation"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--endpoint", help="the Ollama to ask (default the app's); a tuned model is scored from its own model store")
    args = parser.parse_args(argv)
    if not args.off_market:
        print("refused: state --off-market once you have checked the market is closed", file=sys.stderr)
        return 2
    import tempfile
    from pathlib import Path

    from functools import partial

    from aiad.intelligence.runner import run_intelligence
    from aiad.storage.db import connect, migrate
    run = partial(run_intelligence, endpoint=args.endpoint) if args.endpoint else run_intelligence
    with tempfile.TemporaryDirectory() as folder:
        conn = connect(Path(folder) / "r.sqlite3")
        migrate(conn)
        print(json.dumps(replay(args.split, run=run, conn=conn, limit=args.limit), indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
