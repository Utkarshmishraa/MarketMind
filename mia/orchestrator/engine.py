from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from orchestrator.config import Settings
from orchestrator.contracts import CanonicalMarketSnapshot, DataMode, DataStatus, Source
from orchestrator.storage import Repository, utc_iso

# Forecast states that map to actionable decisions
_WATCH_STATES = frozenset({"WATCH_CE", "WATCH_PE", "WATCHING"})
_ARMED_STATES = frozenset({"ARMED"})
_ENTRY_STATES = frozenset({"ENTRY_TRIGGERED"})
_BLOCKED_STATES = frozenset({"CHASE_BLOCKED", "INVALIDATED", "EXPIRED", "CANCELLED"})


def _map_decision(forecast_status: str, direction_bias: str) -> str:
    """Map forecast state + direction to a concise decision token."""
    if forecast_status in _ENTRY_STATES:
        if direction_bias == "CE_BIAS":
            return "ALERT_CE"
        if direction_bias == "PE_BIAS":
            return "ALERT_PE"
    if forecast_status == "WATCH_CE":
        return "WATCH_CE"
    if forecast_status == "WATCH_PE":
        return "WATCH_PE"
    if forecast_status in _ARMED_STATES:
        if direction_bias == "CE_BIAS":
            return "ARMED_CE"
        if direction_bias == "PE_BIAS":
            return "ARMED_PE"
    return "NO_TRADE"


def independence_key(snapshot: CanonicalMarketSnapshot) -> str:
    upstream = (snapshot.metadata.upstream_source or "").strip().upper()
    if "FYERS" in upstream:
        return Source.FYERS.value
    # Anything derived from Kite (including "INSIGHT / KITE_LIVE" from MIA's Kite-backed Insight data
    # service, T-143) is the same source as Zerodha and must never count as independent confirmation.
    if upstream in {"KITE_API", "MCP"} or "KITE" in upstream or "ZERODHA" in upstream:
        return Source.ZERODHA.value
    return snapshot.metadata.source.value


def providers_agree(results: list[dict[str, Any]], settings: Settings,
                    now: datetime | None = None, instrument: str = "NIFTY") -> bool:
    """Canonical point-in-time qualification used before analysis and final signals."""
    now = now or datetime.now(timezone.utc)
    qualified: dict[str, CanonicalMarketSnapshot] = {}
    for result in results:
        snapshot = result.get("snapshot")
        if snapshot is None:
            continue
        meta = snapshot.metadata
        age = (now - meta.observed_at.astimezone(timezone.utc)).total_seconds()
        if (meta.instrument != instrument or meta.mode is not DataMode.LIVE
                or meta.status is not DataStatus.VALID or not -5 <= age <= settings.freshness_seconds):
            continue
        key = independence_key(snapshot)
        if key not in qualified or meta.observed_at > qualified[key].metadata.observed_at:
            qualified[key] = snapshot
    if len(qualified) < 2:
        return False
    prices = [snapshot.price for snapshot in qualified.values()]
    return all(abs(left-right) / ((left+right)/2) * 100 <= settings.max_price_disagreement_pct
               for i, left in enumerate(prices) for right in prices[i+1:])


class DecisionEngine:
    def __init__(self, settings: Settings, repository: Repository) -> None:
        self.settings = settings
        self.repository = repository

    def create_decision(
        self,
        refresh_results: list[dict[str, Any]] | None = None,
        analysis: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        created_at = datetime.now(timezone.utc)
        all_snapshots: list[CanonicalMarketSnapshot] = []
        for result in refresh_results or []:
            snapshot = result.get("snapshot")
            if snapshot is not None:
                all_snapshots.append(snapshot)

        fresh_live: list[CanonicalMarketSnapshot] = []
        stale_sources: list[str] = []
        for snapshot in all_snapshots:
            meta = snapshot.metadata
            age = (
                created_at - meta.observed_at.astimezone(timezone.utc)
            ).total_seconds()
            if (
                meta.mode is DataMode.LIVE
                and meta.status is DataStatus.VALID
                and -5 <= age <= self.settings.freshness_seconds
            ):
                fresh_live.append(snapshot)
            else:
                stale_sources.append(meta.source.value)

        independent: dict[str, CanonicalMarketSnapshot] = {}
        for snapshot in fresh_live:
            key = independence_key(snapshot)
            current = independent.get(key)
            if (
                current is None
                or snapshot.metadata.observed_at > current.metadata.observed_at
            ):
                independent[key] = snapshot

        price_conflicts: list[dict[str, Any]] = []
        observations = list(independent.items())
        for index, (left_source, left) in enumerate(observations):
            for right_source, right in observations[index + 1:]:
                if left.metadata.instrument != right.metadata.instrument:
                    continue
                delta_pct = (
                    abs(left.price - right.price)
                    / ((left.price + right.price) / 2)
                    * 100
                )
                if delta_pct > self.settings.max_price_disagreement_pct:
                    price_conflicts.append(
                        {
                            "source_a": left_source,
                            "source_b": right_source,
                            "price_a": left.price,
                            "price_b": right.price,
                            "difference_pct": round(delta_pct, 5),
                            "threshold_pct": self.settings.max_price_disagreement_pct,
                        }
                    )

        provider_agreement = providers_agree(refresh_results or [], self.settings, created_at)

        # Derive decision from analysis pipeline if available
        analysis_ok = analysis and analysis.get("status") == "OK"
        if analysis_ok:
            forecast = analysis.get("forecast") or {}
            direction = analysis.get("direction") or {}
            risk = analysis.get("risk") or {}
            regime = analysis.get("regime") or {}

            forecast_status = forecast.get("status", "NO_SETUP")
            direction_bias = direction.get("bias", "NEUTRAL")
            data_confidence = direction.get("data_confidence", "LOW")
            risk_decision = risk.get("decision", "WAIT")

            # Risk gate: nothing progresses past NO_TRADE if risk says BLOCKED
            if (not provider_agreement or risk_decision == "BLOCKED"
                    or (forecast_status in _ENTRY_STATES and risk_decision != "ALLOWED")):
                decision_token = "NO_TRADE"
            else:
                decision_token = _map_decision(forecast_status, direction_bias)

            reasons = list(direction.get("reasons") or [])
            if not provider_agreement:
                reasons.append("Two independent fresh live sources must agree before issuing a signal.")
            if forecast_status in _ENTRY_STATES and risk_decision != "ALLOWED":
                reasons.append("Entry requires an ALLOWED risk evaluation.")
            if risk_decision == "BLOCKED":
                reasons += list(risk.get("blocks") or [])
            reasons += list(risk.get("warnings") or [])

            setup_dict = {
                "state": forecast_status,
                "direction": direction_bias,
                "watch_level": forecast.get("watch_level"),
                "entry_trigger": forecast.get("entry_trigger_level"),
                "invalidation": forecast.get("invalidation_level"),
                "quality": forecast.get("trade_quality"),
                "regime": regime.get("regime"),
                "regime_confidence": regime.get("confidence"),
                "warnings": forecast.get("warnings") or [],
            }
        else:
            # No analysis yet — minimal safe defaults
            decision_token = "NO_TRADE"
            data_confidence = "LOW" if len(independent) < 2 or price_conflicts else "PARTIAL"
            reasons = []
            setup_dict = None

            if len(independent) < 2:
                reasons.append(
                    "At least two independent fresh live sources are required."
                )
            if price_conflicts:
                reasons.append(
                    "Independent providers exceed the price conflict threshold."
                )
            if stale_sources:
                reasons.append(
                    "Stale or non-qualifying observations excluded: "
                    + ", ".join(sorted(set(stale_sources)))
                )
            if not analysis_ok and not analysis:
                reasons.append(
                    "Technical indicator pipeline has not run yet — trigger a Refresh."
                )
            elif analysis and analysis.get("status") == "UNAVAILABLE":
                reasons.append(
                    "Analysis unavailable: " + analysis.get("reason", "unknown")
                )

        if len(independent) >= 2 and not price_conflicts:
            if not any("within" in r.lower() or "tolerance" in r.lower() for r in reasons):
                reasons.append(
                    "Independent live prices are within the configured tolerance."
                )

        risk_block = (
            analysis.get("risk", {}).get("blocks") if analysis_ok else None
        ) or reasons[:2]

        decision = {
            "decision_id": str(uuid4()),
            "created_at": utc_iso(created_at),
            "instrument": "NIFTY",
            "decision": decision_token,
            "data_conflict": bool(price_conflicts),
            "conflicts": price_conflicts,
            "data_confidence": (
                direction.get("data_confidence", "LOW")
                if analysis_ok
                else data_confidence
            ),
            "independent_live_sources": sorted(independent),
            "provider_results": [
                {
                    "source": result["source"],
                    "status": result["status"],
                    "latency_ms": result["latency_ms"],
                    "error": result["error"],
                }
                for result in (refresh_results or [])
            ],
            "observations": [
                {
                    "source": snapshot.metadata.source.value,
                    "upstream_source": snapshot.metadata.upstream_source,
                    "instrument": snapshot.metadata.instrument,
                    "observed_at": utc_iso(snapshot.metadata.observed_at),
                    "price": snapshot.price,
                    "mode": snapshot.metadata.mode.value,
                    "status": snapshot.metadata.status.value,
                    "independence_key": independence_key(snapshot),
                }
                for snapshot in all_snapshots
            ],
            "reasons": reasons,
            "setup": setup_dict,
            "risk": {
                "status": (
                    analysis["risk"]["decision"] if analysis_ok else "WAIT"
                ),
                "reasons": risk_block,
            },
            "regime": regime if analysis_ok else None,
            "direction": (
                {**direction, "provider_agreement": provider_agreement}
                if analysis_ok
                else None
            ),
            "methodology_version": "pipeline-v1" if analysis_ok else "initial-no-trade-v1",
        }
        decision["evidence_bundle_id"] = decision["decision_id"]
        decision["mode"] = self.settings.trading_mode
        decision["trade_setup"] = (analysis or {}).get("trade_setup")
        from orchestrator.release import strategy_validation, configuration_version
        decision['configuration_version'] = configuration_version(self.settings.config_dir)
        if self.settings.trading_mode == 'ALERT' and decision['decision'] in {'ALERT_CE', 'ALERT_PE'}:
            approval = strategy_validation(self.settings.config_dir)
            if not approval['passed']:
                decision['decision'] = 'NO_TRADE'
                decision['risk']['status'] = 'BLOCKED'
                decision['risk']['reasons'] = [*(decision['risk']['reasons'] or []), approval['code']]
                decision['reasons'].append('Live entry requires a reviewed strategy validation report matching this configuration.')
        decision["forecast_id"] = (analysis.get("forecast") or {}).get("forecast_id") if analysis else None
        if decision['decision'] in {'ALERT_CE', 'ALERT_PE'}:
            from orchestrator.handoff import tracked_setup
            try:
                # SHADOW also needs a complete plan to describe a hypothetical entry.
                tracked_setup({**decision, 'mode': 'PAPER' if decision['mode'] == 'SHADOW' else decision['mode']})
            except ValueError:
                decision['decision'] = 'NO_TRADE'
                decision['risk']['status'] = 'BLOCKED'
                decision['risk']['reasons'] = [*(decision['risk']['reasons'] or []), 'TRADE_PLAN_INCOMPLETE_OR_INVALID']
                decision['reasons'].append('Entry requires an immutable valid contract, stop, targets and expiry.')
        self.repository.save_decision(decision, evidence={
            "schema_version": "decision-evidence-v1",
            "configuration_version": decision["configuration_version"],
            "decision_id": decision["decision_id"],
            "created_at": decision["created_at"],
            "methodology_version": decision["methodology_version"],
            "observations": decision["observations"],
            "analysis": analysis,
            "provider_agreement": provider_agreement,
            "conflicts": price_conflicts,
            "trading_mode": self.settings.trading_mode,
            "freshness_seconds": self.settings.freshness_seconds,
            "max_price_disagreement_pct": self.settings.max_price_disagreement_pct,
        })
        # Advisory AI analysis by AIAD runs in the background after the decision is final and saved;
        # it can never block, delay or change the decision (submit never raises).
        from orchestrator import aiad_validation
        aiad_validation.submit(self.repository, decision)
        return decision
