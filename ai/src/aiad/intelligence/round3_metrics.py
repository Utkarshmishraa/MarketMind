"""Scores of a probability reader on known outcomes (T-3623 round 3). Standard library only: the training venv imports it too.

HOLD (the trade ended above costs / the line held the day) is the positive class; a reader's call is HOLD when its P(hold) is
at least 0.5. Per group: accuracy with its Wilson 95 % interval, balanced accuracy, hold and fail recall, Brier, log loss, ECE in
5 equal-width bins, and 90 % intervals of accuracy, balanced accuracy and Brier by a date-clustered bootstrap (whole sessions
resampled, so one busy day cannot narrow the interval).
"""
from __future__ import annotations

import math
import random
from typing import Any

SEED = 3623
BOOT = 400
EPS = 1e-6


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 4), round(c + h, 4)]


def _core(ps: list[float], ys: list[bool]) -> dict[str, Any]:
    n = len(ys)
    calls = [p >= 0.5 for p in ps]
    right = sum(c == y for c, y in zip(calls, ys))
    pos = sum(ys)
    hold_r = sum(c and y for c, y in zip(calls, ys)) / pos if pos else None
    fail_r = sum((not c) and (not y) for c, y in zip(calls, ys)) / (n - pos) if n - pos else None
    bal = (hold_r + fail_r) / 2 if hold_r is not None and fail_r is not None else None
    brier = sum((p - y) ** 2 for p, y in zip(ps, ys)) / n
    logloss = -sum(math.log(min(1 - EPS, max(EPS, p))) if y else math.log(min(1 - EPS, max(EPS, 1 - p))) for p, y in zip(ps, ys)) / n
    return {"n": n, "accuracy": right / n, "right": right, "balanced_accuracy": bal, "hold_recall": hold_r, "fail_recall": fail_r,
            "brier": brier, "log_loss": logloss}


def ece(ps: list[float], ys: list[bool], bins: int = 5) -> float:
    total = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, p in enumerate(ps) if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if idx:
            conf = sum(ps[i] for i in idx) / len(idx)
            acc = sum(ys[i] for i in idx) / len(idx)
            total += len(idx) / len(ps) * abs(conf - acc)
    return total


def bootstrap(ps: list[float], ys: list[bool], days: list[str], seed: int = SEED, rounds: int = BOOT) -> dict[str, list[float]]:
    by: dict[str, list[int]] = {}
    for i, d in enumerate(days):
        by.setdefault(d, []).append(i)
    keys = sorted(by)
    rng = random.Random(seed)
    acc, bal, bri = [], [], []
    for _ in range(rounds):
        idx = [i for _ in keys for i in by[rng.choice(keys)]]
        m = _core([ps[i] for i in idx], [ys[i] for i in idx])
        acc.append(m["accuracy"])
        bri.append(m["brier"])
        if m["balanced_accuracy"] is not None:
            bal.append(m["balanced_accuracy"])
    q = lambda v: [round(sorted(v)[int(0.05 * len(v))], 4), round(sorted(v)[int(0.95 * len(v)) - 1], 4)] if v else None  # noqa: E731
    return {"accuracy_90": q(acc), "balanced_accuracy_90": q(bal), "brier_90": q(bri)}


def paired(pa: list[float], pb: list[float], ys: list[bool], days: list[str], seed: int = SEED, rounds: int = BOOT) -> dict[str, Any]:
    """A minus B on the same items, whole sessions resampled together (date-clustered paired bootstrap): accuracy, balanced
    accuracy and Brier differences with their 90 % intervals. Brier below 0 = A better."""
    by: dict[str, list[int]] = {}
    for i, d in enumerate(days):
        by.setdefault(d, []).append(i)
    keys = sorted(by)
    rng = random.Random(seed)
    diffs: dict[str, list[float]] = {"accuracy": [], "balanced_accuracy": [], "brier": []}
    for _ in range(rounds):
        idx = [i for _ in keys for i in by[rng.choice(keys)]]
        ma, mb = _core([pa[i] for i in idx], [ys[i] for i in idx]), _core([pb[i] for i in idx], [ys[i] for i in idx])
        for k in diffs:
            if ma[k] is not None and mb[k] is not None:
                diffs[k].append(ma[k] - mb[k])
    a, b = _core(pa, ys), _core(pb, ys)
    q = lambda v: [round(sorted(v)[int(0.05 * len(v))], 4), round(sorted(v)[int(0.95 * len(v)) - 1], 4)] if v else None  # noqa: E731
    return {k: {"diff": round(a[k] - b[k], 4) if a[k] is not None and b[k] is not None else None, "diff_90": q(v)}
            for k, v in diffs.items()}


def card(ps: list[float], ys: list[bool], days: list[str]) -> dict[str, Any]:
    if not ys:
        return {"n": 0}
    m = _core(ps, ys)
    out = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}
    out["accuracy_95"] = wilson(m["right"], m["n"])
    out["ece_5"] = round(ece(ps, ys), 4)
    out.update(bootstrap(ps, ys, days))
    return out


def table(rows: list[dict[str, Any]], readers: dict[str, dict[str, float]]) -> dict[str, dict[str, Any]]:
    """``rows``: id, setup, date, positive. ``readers``: name -> {id: P(hold)}. Overall and per setup, every reader."""
    groups = {"overall": rows, **{s: [r for r in rows if r["setup"] == s] for s in sorted({r["setup"] for r in rows})}}
    out: dict[str, dict[str, Any]] = {}
    for g, mine in groups.items():
        out[g] = {name: card([ps[r["id"]] for r in mine], [bool(r["positive"]) for r in mine], [r["date"] for r in mine])
                  for name, ps in readers.items() if all(r["id"] in ps for r in mine)}
    return out


def fixed_readers(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """The readers every model is measured against: the numeric reader, the base rate, and FAILS every time."""
    return {"numeric reader": {r["id"]: float(r["numeric_p"]) for r in rows},
            "base rate": {r["id"]: float(r["base_rate"]) for r in rows},
            "fails every time": {r["id"]: 0.0 for r in rows}}


NON_INFERIORITY_BRIER = 0.01


def audit_pass(model: dict[str, Any], numeric: dict[str, Any]) -> tuple[bool, str]:
    """The winner's audit rule, fixed before the audit was read: Brier no worse than the numeric reader's by more than
    ``NON_INFERIORITY_BRIER`` AND balanced accuracy at least the numeric reader's. Only a pass may read the locked split."""
    nb = numeric.get("balanced_accuracy") or 0.5
    if model["brier"] > numeric["brier"] + NON_INFERIORITY_BRIER:
        return False, f"Brier {model['brier']:.3f} worse than the numeric reader's {numeric['brier']:.3f} by more than {NON_INFERIORITY_BRIER}"
    if (model.get("balanced_accuracy") or 0) < nb:
        return False, f"balanced accuracy {model.get('balanced_accuracy')} below the numeric reader's {nb}"
    return True, "Brier within the margin of the numeric reader's and balanced accuracy at least its"


def rank_key(table: dict[str, Any], reader: str = "model") -> tuple[float, float, float, int]:
    """The selection rule (owner, frozen 15 Nov 2026 night, before any Track B score): lowest Brier (to 0.001), then highest
    balanced accuracy (to 0.001), then the higher of the worse of hold and fail recall, then per-setup consistency (the
    number of setups whose Brier is no worse than the numeric reader's). Training loss is diagnostic only. ``table``: a
    ``table()`` result (overall and per setup). Lower sorts first."""
    o = table["overall"][reader]
    recall = min(o.get("hold_recall") or 0.0, o.get("fail_recall") or 0.0)
    steady = sum(1 for g, cards in table.items() if g != "overall" and reader in cards and "numeric reader" in cards
                 and cards[reader]["brier"] <= cards["numeric reader"]["brier"])
    return (round(o["brier"], 3), -round(o.get("balanced_accuracy") or 0.0, 3), -round(recall, 3), -steady)
