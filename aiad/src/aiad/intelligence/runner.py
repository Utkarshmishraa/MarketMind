"""Run an intelligence request: validate input, build evidence, ask a local model, validate output.

Local only (market data never goes to a paid provider from here). The result is always advisory and
always says how it was validated. If no valid answer is produced within the bounded attempts, the
result is `unavailable` with the reasons; a failed answer is never returned as if it were good.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import ValidationError

from aiad.core.chat import decide_model
from aiad.core.router import PrivacyMode, Risk, TaskProfile
from aiad.core.staging import think_options, thinking_available
from aiad.core.trials import run_trial
from aiad.hardware.detector import HardwareSnapshot, snapshot
from aiad.intelligence import market
from aiad.intelligence.contracts import (
    IntelligenceRequest,
    IntelligenceResult,
    ModelExecution,
    Usage,
    Validation,
    ValidationCheck,
)
from aiad.intelligence.safety import ContextRejected, check_context
from aiad.models.registry import build_registry
from aiad.providers.ollama_discovery import DEFAULT_ENDPOINT, discover

SUPPORTED = {(market.DOMAIN, market.TASK_EXPLAIN)}
DEFAULT_FAST_ATTEMPTS = 2
DEFAULT_THINK_ATTEMPTS = 1


def _rejected(req: IntelligenceRequest, why: str) -> IntelligenceResult:
    return IntelligenceResult(
        request_id=req.request_id, domain=req.domain, task=req.task, status="rejected",
        warnings=[why], validation=Validation(passed=False, checks=[
            ValidationCheck(name="input_accepted", passed=False, detail=why)]),
    )


def _freshness(constraints: dict[str, Any]) -> float:
    raw = constraints.get("freshness_seconds", market.DEFAULT_FRESHNESS_SECONDS)
    try:
        return min(3600.0, max(1.0, float(raw)))
    except (TypeError, ValueError):
        return market.DEFAULT_FRESHNESS_SECONDS


def run_intelligence(
    req: IntelligenceRequest,
    conn: sqlite3.Connection,
    *,
    now: datetime | None = None,
    max_attempts: int = DEFAULT_FAST_ATTEMPTS,
    think_attempts: int = DEFAULT_THINK_ATTEMPTS,
    endpoint: str = DEFAULT_ENDPOINT,
    transport: httpx.BaseTransport | None = None,
    snap: HardwareSnapshot | None = None,
    **run_kw: Any,
) -> IntelligenceResult:
    if (req.domain, req.task) not in SUPPORTED:
        known = ", ".join(f"{d}/{t}" for d, t in sorted(SUPPORTED))
        return _rejected(req, f"unsupported domain/task {req.domain}/{req.task}; supported: {known}")
    try:
        check_context(req.context)
        ctx = market.DecisionContext.model_validate(req.context)
    except ContextRejected as exc:
        return _rejected(req, str(exc))
    except ValidationError as exc:
        first = exc.errors()[0]
        return _rejected(req, "context is not a valid decision: " + ".".join(str(p) for p in first["loc"]) + ": " + first["msg"])

    when = now or datetime.now(UTC)
    evidence, quality = market.build_evidence(ctx, when, _freshness(req.constraints))
    base = IntelligenceResult(
        request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable",
        data_quality=quality,
    )
    if quality["level"] != "LIVE_FRESH":
        base.warnings.append(f"Data quality is {quality['level']}: " + "; ".join(quality["reasons"][:4]))

    snap = snap or snapshot()
    models = build_registry(discover(endpoint, transport=transport))
    decision = decide_model(
        None,
        TaskProfile(category=market.CATEGORY_EXPLAIN, risk=Risk.LOW, validation_available=True,
                    privacy_mode=PrivacyMode.LOCAL_ONLY),
        models, snap, conn,
    )
    if decision.action != "run_local" or decision.model_id is None:
        base.warnings.append("analysis unavailable: " + decision.reason)
        return base

    think_ok = False
    if think_attempts > 0:
        think_ok, why = thinking_available(models, decision.model_id, snap)
        if not think_ok:
            base.warnings.append(f"deeper reasoning was not available: {why}")

    last: dict[str, market.Outcome] = {}

    def validate(text: str) -> list[str]:
        outcome = market.validate(text, evidence, quality)
        last["outcome"] = outcome
        return outcome.errors

    def options(n: int) -> dict[str, Any]:
        return think_options() if think_ok and n > max_attempts else {}

    trial = run_trial(
        conn, market.build_prompt(evidence), validate, category=market.CATEGORY_EXPLAIN,
        validator_name="market-explain-grounded", attempt_options=options,
        max_attempts=max_attempts + (think_attempts if think_ok else 0), max_tokens=900,
        timeout=300.0, model=decision.model_id, json_mode=True, endpoint=endpoint,
        transport=transport, snap=snap,
        repair_suffix="Return the complete corrected JSON object only.", **run_kw,
    )

    usage = Usage(attempts=len(trial.attempts))
    path: list[ModelExecution] = []
    for i, a in enumerate(trial.attempts, 1):
        path.append(ModelExecution(
            model_id=a.model_id or decision.model_id, mode="think" if think_ok and i > max_attempts else "fast",
            outcome=a.outcome, failure_type=a.failure_type.value if a.failure_type else None,
        ))
        if a.result:
            usage.prompt_tokens += a.result.prompt_tokens or 0
            usage.completion_tokens += a.result.completion_tokens or 0
            usage.seconds += a.result.total_seconds or 0.0
    usage.seconds = round(usage.seconds, 1)
    base.model_path, base.usage = path, usage

    outcome = last.get("outcome")
    if trial.passed and outcome is not None and outcome.output is not None:
        base.status = "ok"
        base.result = outcome.output
        base.evidence_refs = market.evidence_refs(outcome.output)
        base.uncertainty = outcome.output.get("uncertainty") or None
        base.missing_information = outcome.output.get("missing_information", [])
        base.validation = Validation(passed=True, checks=outcome.checks)
        return base
    base.validation = Validation(passed=False, checks=outcome.checks if outcome else [])
    reasons = trial.final_errors or (outcome.errors if outcome else [])
    base.warnings.append("analysis unavailable: " + "; ".join(reasons[:3]))
    return base
