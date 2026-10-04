"""Explicit assessment of a `market/explain_decision` result (board T-128).

Until now MIA derived SUPPORTED / CONTRADICTED / INCONCLUSIVE itself from AIAD's fields (MIA rules
`mia-aiad-v1` and `mia-aiad-idea-v1` in mia/orchestrator/aiad_validation.py). AIAD now states the label it
means, with the rule and the reasons, so the meaning lives next to the analysis. The rule below is the same
as MIA's, so a host that switches to this field sees identical labels. All earlier fields are unchanged.

The label describes how the advisory analysis relates to the decision's own evidence. It is not a trading
signal, a confidence or an approval.
"""
from __future__ import annotations

from typing import Any

RULE = ("aiad-market-v1: rejected -> ERROR; no validated answer -> UNAVAILABLE; contradictions -> CONTRADICTED; "
        "data not LIVE_FRESH (single-source DEGRADED allowed for live ideas) or missing information -> INCONCLUSIVE; "
        "else SUPPORTED")
LABELS = ("SUPPORTED", "CONTRADICTED", "INCONCLUSIVE", "UNAVAILABLE", "ERROR")
IDEA_MODES = frozenset({"LIVE_IDEA"})


def _single_source_only(quality: dict[str, Any]) -> bool:
    reasons = quality.get("reasons") or []
    return all("independent live sources" in str(r) for r in reasons)


def assess(result: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
    """{"label", "code", "rule", "reasons", "advisory"} for a result dict (IntelligenceResult.model_dump())."""
    idea = str((context or {}).get("mode") or "").upper() in IDEA_MODES

    def out(label: str, code: str | None, *reasons: str) -> dict[str, Any]:
        return {"label": label, "code": code, "rule": RULE, "reasons": [r for r in reasons if r][:4],
                "idea": idea, "advisory": True}

    status = result.get("status")
    if status == "rejected":
        return out("ERROR", "CONTEXT_ERROR", *(result.get("warnings") or [])[:1])
    if status != "ok" or not result.get("result"):
        path = result.get("model_path") or []
        failures = [str(p.get("failure_type")) for p in path if p.get("failure_type")]
        if not path:
            return out("UNAVAILABLE", "MODEL_UNAVAILABLE", *(result.get("warnings") or [])[:1])
        code = "TIMEOUT" if any("timeout" in f.lower() for f in failures) else "INVALID_RESPONSE"
        return out("UNAVAILABLE", code, *(result.get("warnings") or [])[-1:])
    body = result["result"]
    if body.get("contradictions"):
        return out("CONTRADICTED", None, f"{len(body['contradictions'])} contradiction(s) with the evidence")
    quality = result.get("data_quality") or {}
    level = quality.get("level")
    acceptable = level == "LIVE_FRESH" or (idea and level == "DEGRADED" and _single_source_only(quality))
    if not acceptable:
        return out("INCONCLUSIVE", None, f"data quality {level or 'unknown'}")
    if body.get("missing_information"):
        return out("INCONCLUSIVE", None, f"{len(body['missing_information'])} missing information item(s)")
    return out("SUPPORTED", None, "no contradictions, data acceptable, nothing missing")
