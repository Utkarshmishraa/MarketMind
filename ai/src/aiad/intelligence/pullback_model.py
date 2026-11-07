"""The numeric model beside the pullback read (T-3207, owner 7 Nov 2026): how often a dip like this one held its failure level
through the session and through two more, from boosted trees fitted on 2016-2022 stock touches of the 20 EMA and measured
walk-forward to 28 Apr 2024 (core/backtest/tools/pullback_model_bench.py, which wrote ``pullback_model.json``). Plain Python:
no model library, no network, nothing learned here.

Labelled MODEL, never AI: it is a measured frequency, not a language model's read. Its range is the walk-forward record of the
probability band it falls in (what such reads said, what happened, a 90 % interval by date). Most of what it knows is time left
in the session and the distance to the failure level; the facts add a little on top (the bench's report says how much).
Stocks only: on indices it was no better than time left and distance, so an index read gets no number.

It reads the host's numbers, never a price or an order; nothing here reaches a gate, an approval or a size.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
from typing import Any

MODEL_PATH = Path(__file__).with_name("pullback_model.json")
LABEL = "MODEL"
WORDS = {"held_day": "holds the failure level the rest of the session", "held_second": "holds it through the next two sessions too"}


@lru_cache(maxsize=4)
def load(path: str = str(MODEL_PATH)) -> dict[str, Any] | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _bins(values: list[float | None], edges: list[list[float]], bins: int) -> list[int]:
    """A value's bin: how many edges are at or below it (numpy's searchsorted, side right); a missing value takes the last bin."""
    return [bins if v is None or not math.isfinite(v) else bisect_right(cut, v) for v, cut in zip(values, edges)]


def raw_score(target: dict[str, Any], values: list[float | None]) -> float:
    binned = _bins(values, target["edges"], int(target["bins"]))
    score = float(target["start"])
    for tree in target["trees"]:
        node = 0
        for features, cuts in zip(tree["f"], tree["c"]):
            f = features[node]
            node = node * 2 + (1 if f >= 0 and binned[f] > cuts[node] else 0)
        score += tree["v"][node]
    return score


def probability(target: dict[str, Any], values: list[float | None]) -> float:
    a, b = target["platt"]
    z = max(-30.0, min(30.0, a + b * raw_score(target, values)))
    return 1.0 / (1.0 + math.exp(-z))


def band_of(target: dict[str, Any], p: float) -> dict[str, Any]:
    bands = target["bands"]
    return next((band for band in bands if p <= band["to"]), bands[-1])


def read(model_facts: dict[str, Any] | None, model: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The model's numbers for one trigger, or None when there is no model, the facts are for another lane or their names do not
    match the model's (fails closed: no number rather than a number from misread facts)."""
    model = model if model is not None else load()
    if not model or not model_facts or model_facts.get("lane") != model.get("lane") or list(model_facts.get("features") or []) != model["features"]:
        return None
    values = [None if v is None else float(v) for v in model_facts.get("values") or []]
    if len(values) != len(model["features"]):
        return None
    out: dict[str, Any] = {"label": LABEL, "provider": "numeric model", "version": model["version"], "basis": model["basis"]}
    for name, target in model["targets"].items():
        p = probability(target, values)
        band = band_of(target, p)
        wf = target["walk_forward"]
        out[name] = {"probability": round(p, 4), "range": [round(band["low"], 4), round(band["high"], 4)], "band_n": band["n"],
                     "base_rate": round(float(target["base"]), 4), "words": WORDS.get(name, name),
                     "auc": wf["auc"], "auc_time_and_distance_only": wf["auc_time_and_distance_only"]}
    return out


def words(model_read: dict[str, Any] | None) -> str | None:
    """One plain line for the panel and the alert."""
    if not model_read:
        return None
    parts = [f"{model_read[k]['probability'] * 100:.0f} % {model_read[k]['words']} (such reads held {model_read[k]['range'][0] * 100:.0f}-"
             f"{model_read[k]['range'][1] * 100:.0f} %; all touches {model_read[k]['base_rate'] * 100:.0f} %)" for k in WORDS if k in model_read]
    return "Numeric model, not AI: " + "; ".join(parts) + ". Mostly time left and distance to the failure level."
