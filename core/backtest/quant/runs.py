"""The reproducibility record of every quant run (audit 16 Nov 2026, section 12.2). SIMULATED.

A record holds what is needed to rerun a figure and judge it: run id, kind, seed, path count, the parameter hash, the
dataset version (a hash of the exact inputs), the code version, NumPy's version, start / finish / duration, a
convergence table (key metrics and their Monte Carlo standard error as the path count doubles) and a validation status:
NOT ENOUGH DATA (fewer recorded units than ``min_units``), NOT CONVERGED (P(profit)'s SE above ``max_prob_se`` or the
mean moved more than 3 SE between half and all paths) or CONVERGED. ``save`` writes the small manifest JSON to a folder
the caller names; nothing is written by default.
"""
from __future__ import annotations

import json
import math
import os
import time
import uuid
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from backtest.quant import LABEL
from backtest.quant.montecarlo import Paths
from backtest.quant.risk import batch_se, var_es
from backtest.quant.rng import describe

NOT_ENOUGH = "NOT ENOUGH DATA"
NOT_CONVERGED = "NOT CONVERGED"
CONVERGED = "CONVERGED"


def stable_hash(obj) -> str:
    return sha256(json.dumps(obj, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()[:16]


def code_version() -> str:
    """The build commit (MARKETMIND_BUILD_SHA in Docker, else git through shared.observability.version)."""
    env = (os.getenv("MARKETMIND_BUILD_SHA") or "").strip()
    if env:
        return env
    try:
        from shared.observability.version import build_info
        return build_info("jobs")["commit"]
    except (ImportError, OSError, KeyError):   # no checkout and no build stamp: recorded as unknown
        return "unknown"


def convergence(paths: Paths, checkpoints: int = 5) -> list[dict]:
    """Key metrics on the first N/2^k paths (k = checkpoints-1 .. 0): P(profit), mean, 95 % VaR with their SEs."""
    total = paths.steps.sum(axis=1)
    n = len(total)
    rows = []
    for k in range(checkpoints - 1, -1, -1):
        m = max(n >> k, 1)
        t = total[:m]
        p = float((t > 0).mean())
        rows.append({"paths": m, "p_profit": round(p, 5), "p_profit_se": round(math.sqrt(p * (1 - p) / m), 5),
                     "mean": round(float(t.mean()), 4),
                     "mean_se": round(float(t.std(ddof=1) / math.sqrt(m)), 4) if m > 1 else None,
                     "var95": round(var_es(t, 0.95)[0], 4),
                     "var95_se": None if batch_se(t, lambda x: var_es(x, 0.95)[0]) is None
                     else round(batch_se(t, lambda x: var_es(x, 0.95)[0]), 4)})
    return rows


def validation_status(conv: list[dict], units: int, min_units: int = 30, max_prob_se: float = 0.01) -> str:
    if units < min_units:
        return NOT_ENOUGH
    last = conv[-1]
    if last["p_profit_se"] > max_prob_se:
        return NOT_CONVERGED
    if len(conv) >= 2 and last["mean_se"]:
        half = conv[-2]
        if abs(half["mean"] - last["mean"]) > 3 * max(half["mean_se"] or 0.0, last["mean_se"]):
            return NOT_CONVERGED
    return CONVERGED


class RunClock:
    """with RunClock() as c: ...; c.started_at / finished_at / seconds."""

    def __enter__(self):
        self.started_at = datetime.now(timezone.utc).isoformat()
        self._t = time.monotonic()
        return self

    def __exit__(self, *exc):
        self.seconds = round(time.monotonic() - self._t, 3)
        self.finished_at = datetime.now(timezone.utc).isoformat()
        return False


def record(*, kind: str, spec: dict, seed: int, n_paths: int, inputs, clock: RunClock, conv: list[dict] | None,
           status: str, tries_counted: int | None = None) -> dict:
    return {"run_id": uuid.uuid4().hex[:12], "kind": kind, "label": LABEL, "spec": spec, "spec_hash": stable_hash(spec),
            **describe(seed), "seed": int(seed), "n_paths": int(n_paths), "dataset_version": stable_hash(inputs),
            "code_version": code_version(), "started_at": clock.started_at, "finished_at": clock.finished_at,
            "duration_s": clock.seconds, "convergence": conv, "validation_status": status,
            "tries_counted": tries_counted, "never_a_gate": True}


def save(rec: dict, folder: str | Path) -> Path:
    """Write ``manifest.json`` (the record only, small) under ``folder/<run_id>/``."""
    out = Path(folder) / rec["run_id"]
    out.mkdir(parents=True, exist_ok=True)
    path = out / "manifest.json"
    path.write_text(json.dumps(rec, indent=1, default=str), encoding="utf-8")
    return path

