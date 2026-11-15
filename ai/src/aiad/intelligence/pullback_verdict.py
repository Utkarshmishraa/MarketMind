"""The pullback read's verdict, by numbers, never by a language model (T-3623, owner 15 Nov 2026).

Why: on the 7 Nov benchmark (local-data/reviews/2026-11-07-system-review/model-benchmark.txt) Qwen said HOLDING 26 of 29 times and
was right less often than saying FAILING every time; the numeric model (T-3207, ``pullback_model``) ranked the 824 live trigger
points at AUC 0.75 and is calibrated. So the verdict and its probability come from:
  * a stock with the model's facts: the numeric model's same-day probability. It is calibrated, so HOLDING when it says the
    line holds at least half the time, FAILING below that (the more likely outcome);
  * an index, or a stock whose facts were not all held: no model number. On indices the model did no better than time left
    and distance to the failure level alone (bench rule 6 failed), so the read shows that plain measure, says so, and the
    verdict is the base rate: most touches did not hold the line.
The language model only explains the number, says what makes this case different from the base rate and gives news context;
its own call is recorded and scored apart, labelled AI, and never changes the verdict.

Advisory only: nothing here reaches an order, a gate, an approval or a size.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from aiad.intelligence import library, pullback_model

HOLD_AT = 0.5   # a calibrated probability: at or above it holding is the more likely outcome
# the index lane's same-day base rate: index held_day, 13,852 touches, walk-forward test years 2019 to 28 Apr 2024
# (model-benchmark.txt FIGURES, T-3207 bench core/backtest/tools/pullback_model_bench.py, written 7 Nov 2026)
INDEX_BASE_HELD_DAY = 0.261
LABELS = {"numeric model": "MODEL", "base rate": "BASE RATE"}
INDEX_WHY = ("Index: no numeric model. On indices it did no better than time left and distance to the failure level, so this "
             "read shows that plain measure")


def _pct(p: float | None) -> int | None:
    return None if p is None else int(round(p * 100))


def confidence_of(p: float) -> str:
    margin = abs(p - HOLD_AT)
    return "high" if margin >= 0.3 else "moderate" if margin >= 0.15 else "low"


def measure(facts: dict[str, Any]) -> dict[str, Any]:
    """Time left in the session and distance to the failure level in ATR (your side of it is positive): the plain measure
    the index model could not beat. A figure not held is None."""
    line = facts.get("clock_and_line") or {}
    wrong = facts.get("proves_it_wrong") or {}
    side = 1.0 if (facts.get("position") or {}).get("gains_when_underlying", "rises") == "rises" else -1.0
    now, atr, fail = line.get("underlying_now"), line.get("atr"), wrong.get("failure_level")
    distance = None
    if isinstance(now, (int, float)) and isinstance(fail, (int, float)) and isinstance(atr, (int, float)) and atr > 0:
        distance = round(side * (now - fail) / atr, 2)
    elif isinstance(wrong.get("distance_atr"), (int, float)):   # T-3623 test set: the distance in ATR, no prices kept
        distance = round(float(wrong["distance_atr"]), 2)
    return {"minutes_left": (facts.get("time_left") or {}).get("session_minutes_left"), "atr_to_failure_level": distance}


def _measure_words(m: dict[str, Any]) -> str:
    left = f"{m['minutes_left']} min left today" if m.get("minutes_left") is not None else "time left not held"
    far = (f"{m['atr_to_failure_level']:.2f} ATR from the failure level" if m.get("atr_to_failure_level") is not None
           else "distance to the failure level not held")
    return f"{left}, {far}"


def verdict(model_read: dict[str, Any] | None, facts: dict[str, Any], lane: str | None) -> dict[str, Any]:
    """The read's verdict: from the numeric model when it read this trigger, else the lane's base rate (with the plain
    measure for an index). ``lane`` None and no model number: UNCLEAR, nothing to read it by."""
    day = (model_read or {}).get("held_day")
    if day and isinstance(day.get("probability"), (int, float)):
        p, base = float(day["probability"]), float(day["base_rate"])
        read = "HOLDING" if p >= HOLD_AT else "FAILING"
        words = (f"Numeric model, not AI: {_pct(p)} % hold the failure level the rest of today (every touch {_pct(base)} %), "
                 f"so {read}")
        return {"read": read, "confidence": confidence_of(p), "probability": round(p, 4), "probability_pct": _pct(p),
                "base_rate": round(base, 4), "base_rate_pct": _pct(base), "source": "numeric model", "label": "MODEL",
                "lane": "stock", "words": words}
    if lane not in ("stock", "index"):
        return {"read": "UNCLEAR", "confidence": "low", "probability": None, "probability_pct": None, "base_rate": None,
                "base_rate_pct": None, "source": "none", "label": "NONE", "lane": None,
                "words": "No verdict: neither the numeric model nor the line's base rate applies to this read"}
    base = INDEX_BASE_HELD_DAY if lane == "index" else float(((pullback_model.load() or {}).get("targets") or {})
                                                             .get("held_day", {}).get("base", 0.294))
    read = "HOLDING" if base >= HOLD_AT else "FAILING"
    m = measure(facts)
    lead = (f"{INDEX_WHY}: {_measure_words(m)}" if lane == "index"
            else f"Stock: the numeric model could not read this trigger (a fact it needs was not held): {_measure_words(m)}")
    words = f"{lead}. {lane.capitalize()} touches held {_pct(base)} % of the time, so {read} by the base rate"
    return {"read": read, "confidence": "low", "probability": None, "probability_pct": None, "base_rate": round(base, 4),
            "base_rate_pct": _pct(base), "source": "base rate", "label": "BASE RATE", "lane": lane, "measure": m,
            "words": words}


def prompt_facts(v: dict[str, Any]) -> dict[str, Any]:
    """What the language model is given of the verdict: the read, its number and the line's base rate, as whole percents
    so the figures it may restate are exactly these."""
    out = {"verdict": {"read": v["read"], "source": v["source"], "words": v["words"]}}
    if v.get("probability_pct") is not None:
        out["verdict"]["hold_probability_pct"] = v["probability_pct"]
    if v.get("measure"):
        out["verdict"]["measure"] = v["measure"]
    if v.get("base_rate_pct") is not None:
        out["base_rate"] = {"held_pct": v["base_rate_pct"],
                            "words": f"this line held {v['base_rate_pct']} % of the time on past touches of the 20 EMA"}
    return out


def news_fact(underlying: str | None, search: library.Search, now: datetime) -> dict[str, Any]:
    """Recent stored news about the underlying from the knowledge library (the fixed source list; no browsing), as a fact
    the language model may cite for context. None held: named and marked, so it cannot be cited."""
    if not underlying:
        return {"available": False, "why": "no underlying was named"}
    rows, _sources, facts = library.retrieve_for([underlying], search, now)
    if not rows:
        return {"available": False, "why": str(facts.get("reason") or "no stored news")}
    return {"available": True, "note": library.NOTE, "items": rows}
