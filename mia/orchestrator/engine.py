from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from orchestrator.config import Settings
from orchestrator.contracts import CanonicalMarketSnapshot, DataMode, DataStatus, Source
from orchestrator.storage import Repository, utc_iso

_log = logging.getLogger(__name__)
_MODES = ("SHADOW", "PAPER", "ALERT")


def risk_yaml_mode_check(settings: Settings) -> dict[str, Any]:
    """T-220: the trading mode is ONLY the env ORCHESTRATOR_TRADING_MODE (Settings.trading_mode, SHADOW when unset or
    invalid). risk.yaml `mode:` is read here solely to report a mismatch; it never changes the effective mode, so a
    config edit can neither raise the mode above SHADOW nor make the operator believe it did."""
    effective = settings.trading_mode
    declared: Any = None
    status = "MATCH"
    try:
        import yaml
        path = Path(settings.config_dir) / "risk.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
        declared = data.get("mode") if isinstance(data, dict) else None
    except Exception:   # unreadable config: report it, the effective mode is unaffected
        status = "UNREADABLE"
    if status != "UNREADABLE":
        if declared is None:
            status = "ABSENT"
        elif not isinstance(declared, str) or declared.strip().upper() not in _MODES:
            status = "INVALID"
        elif declared.strip().upper() != effective:
            status = "MISMATCH"
    return {"effective_mode": effective, "source": "ORCHESTRATOR_TRADING_MODE",
            "risk_yaml_mode": declared if isinstance(declared, str) or declared is None else repr(declared),
            "status": status}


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
        self.mode_check = risk_yaml_mode_check(settings)
        self._mode_check_logged = False

    def _log_mode_check(self) -> None:
        # Logged on the first decision (after market_observability is configured), once per process.
        if self._mode_check_logged:
            return
        self._mode_check_logged = True
        check = self.mode_check
        if check["status"] != "MATCH":
            _log.warning("Trading mode %s comes from ORCHESTRATOR_TRADING_MODE; risk.yaml mode is %s (%s) and is "
                         "ignored", check["effective_mode"], check["risk_yaml_mode"], check["status"])

    def create_decision(
        self,
        refresh_results: list[dict[str, Any]] | None = None,
        analysis: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._log_mode_check()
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
        from orchestrator.release import configuration_version
        decision['configuration_version'] = configuration_version(self.settings.config_dir)
        # T-365 (P-001 / P-002): the code commit and the full effective-config id behind this decision; the config
        # files + env values behind the id are kept in this database (config_registry) for reconstruction.
        from orchestrator import provenance
        provenance.record(self.repository.connect, self.settings.config_dir)
        decision.update({k: v for k, v in provenance.stamp(None, self.settings.config_dir).items() if k != 'data_source'})
        if self.settings.trading_mode == 'ALERT' and decision['decision'] in {'ALERT_CE', 'ALERT_PE'}:
            # T-220: an ALERT entry needs the FULL release gate set (release.release_status: strategy validation,
            # fresh live provider agreement, complete risk-ALLOWED plan, frozen trigger candles, verified exchange
            # calendar), evaluated on this decision, not only strategy validation.
            failed = alert_release_blocks(self.settings, decision, analysis if analysis_ok else None,
                                          provider_agreement, created_at)
            if failed:
                decision['decision'] = 'NO_TRADE'
                decision['risk']['status'] = 'BLOCKED'
                decision['risk']['reasons'] = [*(decision['risk']['reasons'] or []), *failed]
                decision['reasons'].append('Live entry requires every release gate: a reviewed strategy validation '
                                           'report matching this configuration, fresh independent provider agreement, '
                                           'a complete risk-approved plan, frozen trigger candles and a verified '
                                           'exchange calendar.')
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
            "code_commit": decision["code_commit"], "config_id": decision["config_id"],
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
