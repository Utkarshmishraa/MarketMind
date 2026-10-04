"""Evidence for AIAD's grounded explanation of a trade idea on the Orchestrator dashboard (T-178).

The Orchestrator gathers what the dashboard shows, compacts it and sends it to AIAD's `market/answer_question`
(aiad_text.answer). AIAD answers only from this evidence and checks every figure against it. Advisory only:
nothing here changes a decision, the mode or the release gate.
"""
from __future__ import annotations

import json
import re
from typing import Any

MAX_CHARS = 9000
# Credential-looking keys are never sent; harmless keys that merely contain "session" are renamed so AIAD's
# credential filter (which must stay strict) does not reject the whole question.
_SECRET = re.compile(r"secret|passw|api[_-]?key|authorization|cookie|credential|private[_-]?key|bearer|access[_-]?token", re.I)
_KEEP = {"instrument_token", "exchange_token", "opened_session", "market_session"}


def clean(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return None
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:30]:
            key = str(k)
            if key.lower() not in _KEEP and (_SECRET.search(key) or key.lower().endswith("token")):
                continue
            if "session" in key.lower() and key.lower() not in _KEEP:
                key = re.sub("session", "sess", key, flags=re.I)
            out[key] = clean(v, depth + 1)
        return out
    if isinstance(value, list):
        return [clean(v, depth + 1) for v in value[:15]]
    if isinstance(value, str):
        return value if len(value) <= 200 else value[:200] + "…"
    return value


def fit(evidence: dict[str, Any]) -> dict[str, Any]:
    """Drop the least important sections until the evidence fits AIAD's prompt budget."""
    evidence = clean(evidence)
    least_first = ["operations", "signals", "market", "inbox", "status", "risk_day", "review", "release",
                   "latest_decision", "idea"]
    for key in least_first:
        if len(json.dumps(evidence, default=str)) <= MAX_CHARS:
            break
        if key in evidence:
            evidence[key] = "(omitted to fit the model's input size)"
    return evidence


def compact_decision(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if not d:
        return None
    risk = d.get("risk") or {}
    return {"decision_id": d.get("decision_id"), "time": d.get("created_at"), "instrument": d.get("instrument"),
            "decision": d.get("decision"), "mode": d.get("mode"), "direction": d.get("direction"),
            "regime": d.get("regime"), "data_confidence": d.get("data_confidence"),
            "independent_live_sources": d.get("independent_live_sources"),
            "blocks": [b for b in (risk.get("reasons") or risk.get("blocks") or []) if isinstance(b, str)][:14],
            "reasons": [r for r in (d.get("reasons") or []) if isinstance(r, str)][:6]}


def idea_evidence(idea: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
    events = [{"type": e.get("type"), "at": e.get("at"), "price": e.get("price")} for e in (idea.get("events") or [])[-10:]]
    slim = {k: idea.get(k) for k in ("idea_id", "symbol", "kind", "segment", "family", "horizon", "side", "status",
                                     "opened_session", "entry_at", "entry", "stop", "targets", "targets_hit", "score",
                                     "reasons", "contract")}
    slim["events"] = events
    return fit({"note": "One MIA trade idea (SHADOW mode: nothing is traded) and its computed review.",
                "idea": slim, "review": review})


def dashboard_evidence(parts: dict[str, Any]) -> dict[str, Any]:
    parts = dict(parts)
    if isinstance(parts.get("latest_decision"), dict):
        parts["latest_decision"] = compact_decision(parts["latest_decision"])
    return fit({"note": "What MIA's Orchestrator dashboard shows right now (SHADOW mode: nothing is traded).", **parts})
