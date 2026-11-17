"""T-3656 card 1 (owner spec 16 Nov 2026): the explanation on a live alert, written by a CODE TEMPLATE (T-3790, 17 Nov
2026). AI, EXPERIMENTAL, owner-only.

The verdict is the NUMERIC one: the second-opinion model's chance (``aiad.intelligence.second_opinion``) that core stored
with the alert's entry-time facts (alert_fact_log, T-3651). This module turns those facts into the Track A evidence
(verdict fact, fact ids, ``unknown``) and writes the explanation from them with a fixed template (``template_answer``),
then checks it with the same deterministic checks as the gate (``explainer_check``: schema, verdict kept, cited fact ids
that exist and are available, every figure held by the facts it cites, every capitalised name in the evidence) plus the
output rules (``safety.forbidden_content``). Workstream C (17 Nov, local-data/reviews/2026-11-17-ai-tuning-report.md) on
456 real alerts: the template passed every check, the fine-tuned Round 3 explainer 412 (it turned a chance round and
mixed up facts), the base model 341; so no language model writes this note and no model tag is configured. The card's
verdict is copied from the numeric input; any failure keeps the verdict and says "explanation unavailable".

No future data: the evidence is built from the FACTS body alone (what was known before the alert's time T); a value dated
after T or any outcome field refuses the request (``FutureData``). Nothing here reaches a gate, an approval, eligibility,
sizing or an order.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime
from typing import Any, Callable

from aiad.intelligence import explainer_check
from aiad.intelligence.safety import forbidden_content

WRITER = "code template (no language model)"
TEMPLATE_VERSION = "template-1"
UNAVAILABLE = "explanation unavailable"
OUTCOME_KEYS = frozenset({"outcome", "outcomes", "first_outcome", "realised_r", "exit_type", "exit_at", "exit_price", "closed_at",
                          "held_day"})
# Contract terms, not observations: an option chain's expiry is a later DATE that is known in advance (the exchange lists
# it), so it is never read as a value dated after the alert. Without this every alert with a recorded chain was refused
# (workstream C, 17 Nov 2026: 1,159 of 1,592 logged facts bodies; core shared.contracts.known_before skips it the same way).
CONTRACT_TERMS = frozenset({"expiry"})
_SIDE = {"CE":"call (gains when the underlying rises)", "PE": "put (gains when the underlying falls)"}
_SKIP = {"status", "reason", "symbol"}


class FutureData(ValueError):
    """The request carries something not known at the alert's time."""


def _when(v: Any) -> datetime | date | None:
    if not isinstance(v, str) or len(v) < 10 or not v[:4].isdigit() or v[4] != "-":
        return None
    try:
        return datetime.fromisoformat(v) if len(v) > 10 else date.fromisoformat(v)
    except ValueError:
        return None


def check_known_before(node: Any, at: datetime, path: str = "") -> None:
    """Raise FutureData on an outcome field or any date / time after ``at`` anywhere in ``node``."""
    if isinstance(node, dict):
        for k, v in node.items():
            if str(k) in OUTCOME_KEYS:
                raise FutureData(f"an outcome field is not known at the alert's time: {path}{k}")
            if str(k) in CONTRACT_TERMS:
                continue
            check_known_before(v, at, f"{path}{k}.")
    elif isinstance(node, list):
        for v in node:
            check_known_before(v, at, path)
    else:
        w = _when(node)
        if isinstance(w, datetime) and w.tzinfo is not None and w > at:
            raise FutureData(f"{path.rstrip('.')} is dated after the alert ({node})")
        if type(w) is date and w > at.date():
            raise FutureData(f"{path.rstrip('.')} is dated after the alert's day ({node})")


def _fact(block: Any) -> dict[str, Any]:
    if not isinstance(block, dict) or block.get("status") == "UNKNOWN":
        why = block.get("reason") if isinstance(block, dict) else None
        return {"available": False, "why": str(why or "not recorded")}
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in block.items() if k not in _SKIP and v is not None}


def verdict_of(score: dict[str, Any] | None) -> dict[str, Any] | None:
    """The numeric verdict (Track A's form): WORKS at a chance of at least one half, else FAILS. None without a score, and
    None while the model has no measured skill (review C F-6: ``beats_base`` False, the badge says measuring): no WORKS
    or FAILS word then, and the explainer is not called."""
    from aiad.intelligence.second_opinion import BEATS
    if not isinstance(score, dict) or score.get("probability") is None or not score.get("beats_base"):
        return None
    if score.get("skill_state") != BEATS:
        return None
    p = float(score["probability"])
    return {"read": "WORKS" if p >= 0.5 else "FAILS", "source": f"second-opinion model {score.get('version') or ''}".strip(),
            "works_probability_pct": round(100 * p)}


def evidence_of(facts: dict[str, Any], score: dict[str, Any] | None) -> dict[str, Any]:
    """Track A evidence from one alert's FACTS body and its numeric score. Refuses future data."""
    at = datetime.fromisoformat(str(facts["at"]))
    check_known_before({k: v for k, v in facts.items() if k not in ("at", "session")}, at)
    side = str(facts.get("side") or "")
    ev: dict[str, Any] = {
        "setup": {"family": facts.get("family"), "underlying": facts.get("symbol"), "option": _SIDE.get(side, "not an option")},
        "clock": {"alert_ist": at.strftime("%H:%M")},
        "market_chain": _fact(facts.get("market_chain")), "own_chain": _fact(facts.get("own_chain")),
        "news": _fact(facts.get("news")), "similar": _fact(facts.get("similar"))}
    if isinstance(score, dict) and score.get("base_rate") is not None:
        ev["base_rate"] = {"first_target_before_stop_pct": round(100 * float(score["base_rate"])), "past_alerts": score.get("n")}
    v = verdict_of(score)
    if v is not None:
        ev["verdict"] = v
    return ev


def template_answer(evidence: dict[str, Any]) -> str:
    """T-3790: the explanation of one alert's evidence as the Track A answer (JSON), written by code from the facts it
    cites: the verdict with its chance, the base rate with its count, the similar alerts' win share. A line is written
    only when its fact holds the figure; every figure is copied from the fact it cites."""
    v = evidence["verdict"]
    lines = [{"text": f"The second-opinion model gives a {v['works_probability_pct']} % chance that the first target "
                      f"comes before the stop, so the call is {v['read']}.", "cites": ["verdict"]}]
    base = evidence.get("base_rate") or {}
    if base.get("first_target_before_stop_pct") is not None:
        count = f" over {base['past_alerts']} past alerts" if base.get("past_alerts") else ""
        lines.append({"text": f"Alerts of this kind reached the first target before the stop "
                              f"{base['first_target_before_stop_pct']} % of the time{count}.", "cites": ["base_rate"]})
    similar = evidence.get("similar") or {}
    if explainer_check._available(similar) and similar.get("win_pct") is not None:
        lines.append({"text": f"Similar alerts won {similar['win_pct']} % of the time.", "cites": ["similar"]})
    unknown = sorted(k for k, f in evidence.items() if not explainer_check._available(f))
    return json.dumps({"verdict": v["read"], "why": lines[:3], "unknown": unknown})


def validate(content: str, evidence: dict[str, Any], verdict: str) -> dict[str, Any]:
    got = explainer_check.check(content, evidence, verdict)
    banned = forbidden_content(content or "")
    return {**got, "forbidden": list(banned or []), "passed": explainer_check.passed(got) and not banned}


def explain(facts: dict[str, Any], score: dict[str, Any] | None, *, write: Callable[[dict[str, Any]], str] = template_answer,
            now: Callable[[], datetime] | None = None, clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """The explainer card. ``verdict`` is the numeric one, always; ``status`` ok / rejected / unavailable. Shown only under
    the measured-skill rule: no numeric verdict (``verdict_of`` None while the model has no measured skill), no words."""
    from datetime import timezone
    stamp = (now or (lambda: datetime.now(timezone.utc)))().isoformat(timespec="seconds")
    numeric = verdict_of(score)
    card: dict[str, Any] = {"label": "AI", "experimental": True, "model": WRITER, "prompt_version": TEMPLATE_VERSION,
                            "at": stamp, "latency_ms": None, "verdict": numeric, "status": "unavailable", "why": None,
                            "unknown": None, "validation": None, "words": UNAVAILABLE}
    if numeric is None:
        return {**card, "words": f"{UNAVAILABLE}: no numeric verdict for this alert yet"}
    try:
        evidence = evidence_of(facts, score)
    except (FutureData, KeyError, ValueError) as exc:
        return {**card, "words": f"{UNAVAILABLE}: {exc}"[:240]}
    started = clock()
    content = write(evidence)
    latency = round((clock() - started) * 1000)
    checked = validate(content, evidence, numeric["read"])
    if not checked["passed"]:
        return {**card, "latency_ms": latency, "status": "rejected", "validation": checked,
                "words": f"{UNAVAILABLE}: the answer failed its checks"}
    body = explainer_check._parse(content)
    return {**card, "latency_ms": latency, "status": "ok", "validation": checked, "why": body["why"],
            "unknown": body["unknown"], "words": None}
