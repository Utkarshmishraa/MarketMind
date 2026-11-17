"""The mood label: a transparent, weighted vote of the parts' readings (config/mood.yaml weights and label cut-offs).

score = sum(weight x reading) / sum(weight) over the parts that read their data (readings -2 .. +2). A part may carry
its own ``weight`` (an index's breadth read across the whole F&O market counts at breadth.market_wide_weight).
The word is the score's place on the scale (T-3834, owner 17 Nov 2026: "Strongly bullish" was said for +1.0 of 2):
  |score| >= strong_at         -> Strongly bullish / Strongly bearish (only near the end of the scale)
  |score| >= lean_at           -> Bullish / Bearish
  otherwise                    -> Mixed when one part reads bullish and another bearish, else Quiet
  fewer than min_parts parts   -> Not enough data
When a whole part reads the other way the label adds ", mixed" ("Bullish, mixed"). ``against`` lists every part that
reads the other way AND every vote inside a part that does (the put-call ratio inside option positioning), so the
dissent is never hidden behind a summed part. The answer also lists the parts that drove the label and the confidence:
how many parts had data out of the parts that apply. INFORMATION ONLY: never a gate, a size or an approval.
"""
from __future__ import annotations

from ideas.mood.config import STATUS, STATUS_REASON

STRONG_BULL, BULL, MIXED, QUIET, BEAR, STRONG_BEAR, NO_DATA = (
    "Strongly bullish", "Bullish", "Mixed", "Quiet", "Bearish", "Strongly bearish", "Not enough data")
LABELS = (STRONG_BULL, BULL, MIXED, QUIET, BEAR, STRONG_BEAR, NO_DATA)
MIXED_SUFFIX = ", mixed"
TONE = {STRONG_BULL: "ok", BULL: "ok", MIXED: "info", QUIET: "info", BEAR: "dec", STRONG_BEAR: "dec", NO_DATA: "info"}
# the votes inside a part, in words (ideas.mood.parts.positioning facts["votes"])
VOTE_NAMES = {"pcr": "put-call ratio", "call_buildup": "call build-up", "put_buildup": "put build-up",
              "oi_tilt": "open interest added near the money"}
NOT_THIS = "The market's day so far, not this contract."
NOT_MEASURED = "Not measured against outcomes yet."


def weight_of(p: dict, weights: dict) -> float:
    own = p.get("weight")
    return float(own) if isinstance(own, (int, float)) and not isinstance(own, bool) else float(weights.get(p["key"], 0))


def word(score: float | None, cfg: dict) -> str | None:
    """The label word of a score by its place on the scale (None in the middle band: Mixed or Quiet say it)."""
    if score is None:
        return None
    lab, size = cfg["label"], abs(float(score))
    if size >= float(lab["strong_at"]):
        return STRONG_BULL if score > 0 else STRONG_BEAR
    if size >= float(lab["lean_at"]):
        return BULL if score > 0 else BEAR
    return None


def word_for(score: float | None, stored_label: str | None, cfg: dict) -> str:
    """The word a stored read counts under TODAY: its raw score placed by the current cut-offs; the middle band and a read
    without a score keep their stored word (Mixed / Quiet / Not enough data). An old row stored 'Strongly bullish' at
    +1.00 is read as 'Bullish' (the record keeps the raw score, so a cut-off change never breaks it)."""
    w = word(score, cfg) if isinstance(score, (int, float)) and not isinstance(score, bool) else None
    if w:
        return w
    base = str(stored_label or NO_DATA).split(",")[0].strip()
    if isinstance(score, (int, float)) and not isinstance(score, bool) and base not in (MIXED, QUIET):
        return QUIET   # a stored lean word whose score now sits in the middle band
    return base


def dissent(counted: list[dict], sign: int) -> list[str]:
    """Every part reading the other way, then every vote inside a part that does (named with its part)."""
    if not sign:
        return []
    out = [p["name"] for p in counted if p["reading"] * sign < 0]
    for p in counted:
        votes = (p.get("facts") or {}).get("votes")
        if p["reading"] * sign < 0 or not isinstance(votes, dict):
            continue
        out += [f"{VOTE_NAMES.get(k, k)} (in {p['name'].lower()})" for k, v in votes.items()
                if isinstance(v, (int, float)) and v * sign < 0]
    return out


def compose(parts: list[dict], cfg: dict) -> dict:
    weights, lab = cfg["weights"], cfg["label"]
    counted = [p for p in parts if p.get("reading") is not None and weight_of(p, weights) > 0]
    applies = [p for p in parts if weight_of(p, weights) > 0]
    out = {"parts_with_data": len(counted), "parts_total": len(applies),
           "confidence": f"{len(counted)} of {len(applies)} parts", "drivers": [], "against": [], "mixed": False,
           "status": STATUS, "status_reason": STATUS_REASON, "information_only": True,
           "not_this": f"{NOT_THIS} {NOT_MEASURED}"}
    if len(counted) < int(lab["min_parts"]):
        return {**out, "label": NO_DATA, "label_word": NO_DATA, "score": None, "tone": TONE[NO_DATA],
                "why": f"only {len(counted)} of {len(applies)} parts had data (needs {lab['min_parts']})"}
    total_w = sum(weight_of(p, weights) for p in counted)
    score = round(sum(weight_of(p, weights) * p["reading"] for p in counted) / total_w, 2)
    sign = 1 if score > 0 else -1 if score < 0 else 0
    split = any(p["reading"] > 0 for p in counted) and any(p["reading"] < 0 for p in counted)
    base = word(score, cfg) or (MIXED if split else QUIET)
    mixed = base not in (MIXED, QUIET) and split
    drivers = [p["name"] for p in counted if sign and p["reading"] * sign > 0]
    against = dissent(counted, sign)
    if not sign:   # a balanced score: both sides are listed as they read
        drivers = [p["name"] for p in counted if p["reading"] > 0]
        against = [p["name"] for p in counted if p["reading"] < 0]
    label = base + (MIXED_SUFFIX if mixed else "")
    return {**out, "label": label, "label_word": base, "score": score, "mixed": mixed,
            "tone": "info" if mixed else TONE[base], "drivers": drivers, "against": against,
            "why": f"weighted reading {score:+.2f} on a scale of -2 to +2"}


def chip_text(mood: dict) -> str:
    """'Market mood: Bearish · 4 of 6 parts' (the idea-row chip and one-line reads)."""
    return f"Market mood: {mood.get('label', NO_DATA)} · {mood.get('confidence', '0 of 0 parts')}"
