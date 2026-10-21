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


# T-409 / U1 (user 8 Oct 2026): the token of every usable NIFTY pipeline cycle. Not an entry, not a watch, no sound.
CONTEXT_DECISION = "CONTEXT"


def independence_key(snapshot: CanonicalMarketSnapshot) -> str:
    upstream = (snapshot.metadata.upstream_source or "").strip().upper()
    # Owner 20 Oct: the remote Fyers-backed feed is retired; no source here is independent of Kite.
    # Anything derived from Kite (including "INSIGHT / KITE_LIVE" from MIA's Kite-backed Insight data
    # service, T-143) is the same source as Zerodha and must never count as independent confirmation.
    if upstream in {"KITE_API", "MCP"} or "KITE" in upstream or "ZERODHA" in upstream:
        return Source.ZERODHA.value
    return snapshot.metadata.source.value


def _qualified_sources(results: list[dict[str, Any]], settings: Settings, now: datetime,
                       instrument: str) -> dict[str, CanonicalMarketSnapshot]:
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
    return qualified


# T-409 / U2 (user 8 Oct 2026, 'use kite'): the source state replaces the "two independent sources must agree" rule.
SOURCE_AGREE, SOURCE_DISAGREE, SOURCE_SINGLE, SOURCE_NONE = "AGREE", "DISAGREE", "SINGLE_SOURCE", "NONE"
SOURCE_USABLE = frozenset({SOURCE_AGREE, SOURCE_SINGLE})


def provider_source_state(results: list[dict[str, Any]], settings: Settings, now: datetime | None = None,
                          instrument: str = "NIFTY") -> dict[str, Any]:
    """AGREE: two or more independent fresh live keys within tolerance. DISAGREE: two or more beyond tolerance (still a
    hard block). SINGLE_SOURCE: one independent key (Kite; Insight is Kite-built and keyed ZERODHA): not a block by
    itself, integrity is checked instead (orchestrator/data_integrity.py). NONE: no fresh live source.
    ``latest`` is the freshest observation of each key, fresh or not, for the SPOT_FRESH integrity check."""
    now = now or datetime.now(timezone.utc)
    qualified = _qualified_sources(results, settings, now, instrument)
    latest: dict[str, dict[str, Any]] = {}
    for result in results:
        snapshot = result.get("snapshot")
        if snapshot is None or snapshot.metadata.instrument != instrument:
            continue
        key = independence_key(snapshot)
        stamp = snapshot.metadata.observed_at.astimezone(timezone.utc)
        if key not in latest or stamp.isoformat() > latest[key]["observed_at"]:
            latest[key] = {"observed_at": stamp.isoformat(), "price": snapshot.price}
    keys = sorted(qualified)
    if not keys:
        state, label = SOURCE_NONE, "No fresh live price source"
    elif len(keys) == 1:
        state = SOURCE_SINGLE
        label = ("Single live source: Kite (Insight is computed from Kite and is not an independent source)"
                 if keys[0] == "ZERODHA" else f"Single live source: {keys[0]}")
    else:
        prices = [qualified[k].price for k in keys]
        agree = all(abs(left-right) / ((left+right)/2) * 100 <= settings.max_price_disagreement_pct
                    for i, left in enumerate(prices) for right in prices[i+1:])
        state = SOURCE_AGREE if agree else SOURCE_DISAGREE
        label = ("Independent live sources agree within tolerance" if agree
                 else "Independent live sources disagree beyond tolerance")
    return {"state": state, "keys": keys, "label": label, "latest": latest}


def providers_agree(results: list[dict[str, Any]], settings: Settings,
                    now: datetime | None = None, instrument: str = "NIFTY") -> bool:
    """Canonical point-in-time qualification: True only when two independent fresh live sources agree. Kept for the
    release ALERT gate and old callers; the NIFTY context path uses provider_source_state (T-409 / U2)."""
    return provider_source_state(results, settings, now, instrument)["state"] == SOURCE_AGREE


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
        persist: bool = True,
    ) -> dict[str, Any]:
        """``persist=False`` (T-442, GET /decision on an empty database) builds the same decision and writes nothing:
        no provenance row, no saved decision and no AIAD validation request."""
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

        source = provider_source_state(refresh_results or [], self.settings, created_at)
        provider_agreement = source["state"] == SOURCE_AGREE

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

            # T-409 / U1 (user 8 Oct 2026): the NIFTY pipeline is the market-context card. It never produces an entry
            # (ALERT_*), a watch/armed alarm or a hand-off: a usable cycle is recorded as CONTEXT and its risk
            # findings are informational. U5: any new NIFTY entry logic is built in the ideas engine and stays
            # silent until the promotion rule passes; this path has no alert token to promote.
            if source["state"] in SOURCE_USABLE:
                decision_token = CONTEXT_DECISION
            else:
                decision_token = "NO_TRADE"

            reasons = list(direction.get("reasons") or [])
            if source["state"] == SOURCE_DISAGREE:
                reasons.append("Independent live sources disagree beyond tolerance: no market context this cycle.")
            elif source["state"] == SOURCE_NONE:
                reasons.append("No fresh live price source: no market context this cycle.")
            else:
                reasons.append(source["label"] + ".")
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
            data_confidence = "LOW" if not independent or price_conflicts else "PARTIAL"
            reasons = []
            setup_dict = None

            if not independent:   # T-409 / U2: one fresh live source (Kite) is enough; none is not
                reasons.append("No fresh live price source.")
            elif len(independent) == 1:
                reasons.append(source["label"] + ".")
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

        # T-951: risk.reasons holds block CODES only (empty when nothing blocks). It used to fall back to the first two
        # reason sentences ("CE bias: score 59 ...") on a cycle without blocks, and T-928's study counted those as hard
        # blocks (47 ALLOWED cycles read as "0 passed"). The sentences are kept under risk.explanations.
        risk_block = list((analysis.get("risk") or {}).get("blocks") or []) if analysis_ok else []
        explanations = [r for r in reasons if r not in risk_block]
        option_ev = (analysis or {}).get("insight_option_evidence") if analysis_ok else None
        # T-951: why the option evidence was (un)available is stored with the decision (T-949 had to infer it).
        option_evidence = ({k: option_ev.get(k) for k in ("status", "reason", "block") if option_ev.get(k) is not None}
                           if isinstance(option_ev, dict) else None)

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
                # T-409 / U1: a CONTEXT cycle's risk findings are informational (no entry exists to gate); the
                # underlying evaluation is kept under "evaluation" for the record.
                "status": (
                    "INFORMATIONAL" if decision_token == CONTEXT_DECISION
                    else analysis["risk"]["decision"] if analysis_ok else "WAIT"
                ),
                "evaluation": analysis["risk"].get("decision") if analysis_ok else None,
                "reasons": risk_block,
                "explanations": explanations,
                "option_evidence": option_evidence,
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
        decision["trade_setup"] = None   # T-409 / U1: the NIFTY pipeline never hands off an entry plan
        decision["source_state"] = {k: v for k, v in source.items() if k != "latest"}
        decision["nifty_context"] = (analysis or {}).get("nifty_context") if analysis_ok else None
        from orchestrator.release import configuration_version
        decision['configuration_version'] = configuration_version(self.settings.config_dir)
        # T-365 (P-001 / P-002): the code commit and the full effective-config id behind this decision; the config
        # files + env values behind the id are kept in this database (config_registry) for reconstruction.
        from orchestrator import provenance
        if persist:
            provenance.record(self.repository.connect, self.settings.config_dir)
        decision.update({k: v for k, v in provenance.stamp(None, self.settings.config_dir).items() if k != 'data_source'})
        decision["forecast_id"] = (analysis.get("forecast") or {}).get("forecast_id") if analysis else None
        # T-409 / U1 + U5 guard: the release ALERT gate and the Tracker hand-off (tracked_setup) are no longer reachable
        # from this engine; a CONTEXT/NO_TRADE token can never become an entry. test_t409_nifty_context.py asserts it.
        assert decision["decision"] in {CONTEXT_DECISION, "NO_TRADE"}, decision["decision"]
        if not persist:
            return decision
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
            "source_state": source,
            "conflicts": price_conflicts,
            "trading_mode": self.settings.trading_mode,
            "freshness_seconds": self.settings.freshness_seconds,
            "max_price_disagreement_pct": self.settings.max_price_disagreement_pct,
        })
        # Advisory AI analysis by AIAD runs in the background after the decision is final and saved;
        # it can never block, delay or change the decision (submit never raises).
        _log_outcome(decision, source["state"])
        from orchestrator import aiad_validation
        aiad_validation.submit(self.repository, decision)
        return decision


def decision_outcome(decision: dict[str, Any], source_state: str) -> tuple[str, list[str]]:
    """T-1188 (spec 16): PASS (usable market context), BLOCK (a risk block or no usable live source: fail closed) or
    HOLD (sources usable, analysis not ready), with the reason codes behind it."""
    codes = [str(c) for c in ((decision.get("risk") or {}).get("reasons") or [])]
    if decision.get("decision") == CONTEXT_DECISION:   # T-409: risk codes on a CONTEXT cycle are informational
        return "PASS", codes
    if source_state not in SOURCE_USABLE:
        return "BLOCK", ["NO_LIVE_SOURCE" if source_state == SOURCE_NONE else f"SOURCE_{source_state}"] + codes
    if codes:
        return "BLOCK", codes
    return "HOLD", ["ANALYSIS_NOT_READY"]


def _token(value: Any) -> str:
    return "_".join(str(value).split()) or "-"


def _log_outcome(decision: dict[str, Any], source_state: str) -> None:
    """One INFO line per saved decision in the existing `event key=value` message form (console_text renders it)."""
    outcome, codes = decision_outcome(decision, source_state)
    _log.info("decision_outcome decision_id=%s symbol=%s outcome=%s reasons=%s strategy=%s policy=%s",
              decision["decision_id"], _token(decision.get("instrument")), outcome,
              ",".join(_token(c) for c in codes) or "none", _token(decision.get("methodology_version")),
              _token(str(decision.get("config_id") or decision.get("configuration_version") or "unknown")[:12]))
