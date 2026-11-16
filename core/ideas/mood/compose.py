"""The mood label: a transparent, weighted vote of the parts' readings (config/mood.yaml weights and label cut-offs).

score = sum(weight x reading) / sum(weight) over the parts that read their data (readings -2 .. +2).
  |score| >= strong_at         -> Strongly bullish / Strongly bearish
  |score| >= lean_at           -> Bullish / Bearish
  otherwise                    -> Mixed when one part reads bullish and another bearish, else Quiet
  fewer than min_parts parts   -> Not enough data
The answer lists the parts that drove the label (same sign as the score), the parts that disagree (opposite sign) and
the confidence: how many parts had data out of the parts that apply. INFORMATION ONLY: never a gate, a size or an approval.
"""
from __future__ import annotations

from ideas.mood.config import STATUS, STATUS_REASON

STRONG_BULL, BULL, MIXED, QUIET, BEAR, STRONG_BEAR, NO_DATA = (
    "Strongly bullish", "Bullish", "Mixed", "Quiet", "Bearish", "Strongly bearish", "Not enough data")
LABELS = (STRONG_BULL, BULL, MIXED, QUIET, BEAR, STRONG_BEAR, NO_DATA)
TONE = {STRONG_BULL: "ok", BULL: "ok", MIXED: "info", QUIET: "info", BEAR: "dec", STRONG_BEAR: "dec", NO_DATA: "info"}


def compose(parts: list[dict], cfg: dict) -> dict:
    weights, lab = cfg["weights"], cfg["label"]
    counted = [p for p in parts if p.get("reading") is not None and float(weights.get(p["key"], 0)) > 0]
    applies = [p for p in parts if float(weights.get(p["key"], 0)) > 0]
    out = {"parts_with_data": len(counted), "parts_total": len(applies),
           "confidence": f"{len(counted)} of {len(applies)} parts", "drivers": [], "against": [],
           "status": STATUS, "status_reason": STATUS_REASON, "information_only": True}
    if len(counted) < int(lab["min_parts"]):
        return {**out, "label": NO_DATA, "score": None, "tone": TONE[NO_DATA],
                "why": f"only {len(counted)} of {len(applies)} parts had data (needs {lab['min_parts']})"}
    total_w = sum(float(weights[p["key"]]) for p in counted)
    score = round(sum(float(weights[p["key"]]) * p["reading"] for p in counted) / total_w, 2)
    size = abs(score)
    if size >= float(lab["strong_at"]):
        label = STRONG_BULL if score > 0 else STRONG_BEAR
    elif size >= float(lab["lean_at"]):
        label = BULL if score > 0 else BEAR
    elif any(p["reading"] > 0 for p in counted) and any(p["reading"] < 0 for p in counted):
        label = MIXED
    else:
        label = QUIET
    sign = 1 if score > 0 else -1 if score < 0 else 0
    drivers = [p["name"] for p in counted if sign and p["reading"] * sign > 0]
    against = [p["name"] for p in counted if sign and p["reading"] * sign < 0]
    if not sign:   # a balanced score: both sides are listed as they read
        drivers = [p["name"] for p in counted if p["reading"] > 0]
        against = [p["name"] for p in counted if p["reading"] < 0]
    return {**out, "label": label, "score": score, "tone": TONE[label], "drivers": drivers, "against": against,
            "why": f"weighted reading {score:+.2f} on a scale of -2 to +2"}


def chip_text(mood: dict) -> str:
    """'Market mood: Bearish · 4 of 6 parts' (the idea-row chip and one-line reads)."""
    return f"Market mood: {mood.get('label', NO_DATA)} · {mood.get('confidence', '0 of 0 parts')}"
