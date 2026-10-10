# T-370 (D-007), 9 Oct 2026: code REMOVED from mia/orchestrator/engine.py because nothing calls it (call-graph check:
# no reference in mia/, aiad/, scripts/, deploy/, tests/). Kept here per the user rule; restore by pasting the
# block back at the original line. See archive/removed-code/2026-10-09/README.md.
# This file is an archive fragment, not an importable module.


# --- _InFlightDecision (was mia/orchestrator/engine.py:43) ---
class _InFlightDecision:
    """Presents the decision being created as the 'latest decision' so release.release_status() evaluates the exact
    same gate set for the ALERT guard as /release reports (one gate definition, no copy)."""
    def __init__(self, decision: dict[str, Any], analysis: dict[str, Any] | None, provider_agreement: bool) -> None:
        self._decision = decision
        self._evidence = {"analysis": analysis or {}, "provider_agreement": provider_agreement}

    def latest_decision(self) -> dict[str, Any]:
        return self._decision

    def decision_evidence(self, decision_id: str) -> dict[str, Any] | None:
        return self._evidence if decision_id == self._decision.get("decision_id") else None


# --- alert_release_blocks (was mia/orchestrator/engine.py:57) ---
def alert_release_blocks(settings: Settings, decision: dict[str, Any], analysis: dict[str, Any] | None,
                         provider_agreement: bool, now: datetime) -> list[str]:
    """Failing release-gate codes for an ALERT entry (empty = every gate passed). Any error is a block."""
    from orchestrator.release import release_status
    try:
        status = release_status(settings, _InFlightDecision(decision, analysis, provider_agreement), now)
        gates = status["gates"]
        failed = [g["code"] for g in gates if g.get("passed") is not True]
        if status.get("status") != "READY" and not failed:
            failed = ["RELEASE_STATUS_NOT_READY"]
    except Exception:
        _log.warning("Release gates could not be evaluated; ALERT entry blocked")
        return ["RELEASE_GATES_UNAVAILABLE"]
    # Strategy-validation codes keep their own names (STRATEGY_*); the others say which gate failed.
    return [code if code.startswith("STRATEGY_") else f"RELEASE_GATE_FAILED_{code}" for code in failed]
