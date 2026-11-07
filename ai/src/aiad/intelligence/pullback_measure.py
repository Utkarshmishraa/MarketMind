"""Measure the pullback read before going live, step 2 of 2 (owner 7 Nov 2026). Off-market only: the caller states it with
--off-market, because this runs the local model on the GPU the live session uses.

Times each read written by step 1 (core `trades.pullback_replay`) through the real path (`run_intelligence`, a throwaway
database), and samples the GPU and Ollama while it runs: seconds per read, how many pass the checks, the mix of reads,
and memory and GPU use with what Ollama has loaded. Honest model evidence: measured here, on this machine, today.

    python -m aiad.intelligence.pullback_measure --reads reads.jsonl --off-market
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

from aiad.intelligence import pullback
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT
from aiad.storage.db import connect, migrate


def _command(*args: str) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=10, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gpu_sample() -> dict[str, float] | None:
    out = _command("nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits")
    try:
        used, total, busy = (float(x) for x in out.splitlines()[0].split(","))
    except (IndexError, ValueError):
        return None
    return {"memory_used_mib": used, "memory_total_mib": total, "gpu_percent": busy}


def loaded_models() -> list[dict[str, Any]]:
    """What Ollama holds now, its name and memory, from its own read."""
    try:
        rows = httpx.get(f"{DEFAULT_ENDPOINT}/api/ps", timeout=5.0).json().get("models") or []
    except (httpx.HTTPError, ValueError):
        return []
    return [{"name": m.get("name"), "size_gb": round(float(m.get("size") or 0) / 1e9, 1),
             "vram_gb": round(float(m.get("size_vram") or 0) / 1e9, 1)} for m in rows]


class Sampler(threading.Thread):
    """GPU every second while the reads run."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.samples: list[dict[str, float]] = []
        self.done = threading.Event()

    def run(self) -> None:
        while not self.done.wait(1.0):
            got = gpu_sample()
            if got:
                self.samples.append(got)


def percentile(values: list[float], share: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(share * len(ordered)))], 1)


def measure(contexts: list[dict[str, Any]], database: Path, budget: float) -> dict[str, Any]:
    conn = connect(database)
    migrate(conn)
    before = gpu_sample()
    sampler = Sampler()
    sampler.start()
    seconds, states, reads, reasons, tokens = [], Counter(), Counter(), [], []
    samples = []
    for raw in contexts:
        started = time.monotonic()
        request = IntelligenceRequest(domain=pullback.DOMAIN, task=pullback.TASK, context=raw)
        result = run_intelligence(request, conn, deadline=time.monotonic() + budget)
        took = time.monotonic() - started
        outcome = pullback.outcome_of(result, pullback.PullbackContext.model_validate(raw))
        seconds.append(took)
        states[outcome["state"]] += 1
        tokens.append(result.usage.completion_tokens)
        if outcome.get("read"):
            reads[outcome["read"]] += 1
        if outcome.get("reason"):
            reasons.append(f"{outcome['reason']} [{'; '.join(result.warnings)}]"[:300])
        if len(samples) < 3 and outcome.get("why"):
            samples.append({"read": outcome["read"], "confidence": outcome["confidence"], "why": outcome["why"],
                            "add": (outcome.get("add") or {}).get("words")})
    sampler.done.set()
    sampler.join()
    conn.close()
    used = [x["memory_used_mib"] for x in sampler.samples]
    busy = [x["gpu_percent"] for x in sampler.samples]
    return {"reads": len(contexts), "states": dict(states), "read_mix": dict(reads),
            "seconds": {"mean": round(sum(seconds) / len(seconds), 1) if seconds else None, "p50": percentile(seconds, 0.5),
                        "p90": percentile(seconds, 0.9), "max": round(max(seconds), 1) if seconds else None},
            "completion_tokens_mean": round(sum(tokens) / len(tokens), 1) if tokens else None,
            "gpu_before": before,
            "gpu_during": {"memory_mib_max": max(used, default=None), "percent_mean": round(sum(busy) / len(busy), 1) if busy else None,
                           "percent_max": max(busy, default=None)},
            "ollama_loaded": loaded_models(), "reasons": Counter(reasons).most_common(8), "samples": samples}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reads", required=True, type=Path)
    parser.add_argument("--budget-seconds", type=float, default=120.0)
    parser.add_argument("--off-market", action="store_true")
    parser.add_argument("--also-load", help="another model to hold beside it, as live (OLLAMA_MAX_LOADED_MODELS=2)")
    args = parser.parse_args(argv)
    if not args.off_market:
        print("refused: state --off-market once you have checked the market is closed", file=sys.stderr)
        return 2
    if args.also_load:
        httpx.post(f"{DEFAULT_ENDPOINT}/api/embed", json={"model": args.also_load, "input": "load", "keep_alive": "10m"},
                   timeout=60.0).raise_for_status()
    contexts = [json.loads(line) for line in args.reads.read_text(encoding="utf-8").splitlines() if line.strip()]
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(measure(contexts, Path(folder) / "measure.sqlite3", args.budget_seconds), indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
