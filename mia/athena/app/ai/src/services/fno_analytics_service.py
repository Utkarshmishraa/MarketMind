from __future__ import annotations

from datetime import datetime

from src.dto.canonical_contracts import ValidationStatus
from src.dto.fno_dto import FNOAnalyticsDTO, FNOEngineExecutionDTO
from src.engines import CalculationContext, ExpectedMoveEngine, MaxPainEngine, PCREngine
from src.services.fno_risk_gate import evaluate_fno_risk


def compose_fno_analytics(analytics: FNOAnalyticsDTO) -> FNOAnalyticsDTO:
    """Recalculate derived positioning fields from the canonical option chain."""

    if not analytics.option_chain:
        raise ValueError("F&O analytics requires an option chain")

    as_of = datetime.fromisoformat(analytics.timestamp.replace("Z", "+00:00"))
    snapshot_id = f"{analytics.symbol}:{analytics.timestamp}"

    pcr_engine = PCREngine()
    pcr_result = pcr_engine.run(
        analytics.option_chain,
        context=CalculationContext(
            input_snapshot_id=snapshot_id,
            as_of=as_of,
            engine_version=pcr_engine.engine_version,
            methodology_version=pcr_engine.methodology_version,
        ),
    )
    max_pain_engine = MaxPainEngine()
    max_pain_result = max_pain_engine.run(
        analytics.option_chain,
        context=CalculationContext(
            input_snapshot_id=snapshot_id,
            as_of=as_of,
            engine_version=max_pain_engine.engine_version,
            methodology_version=max_pain_engine.methodology_version,
        ),
    )
    expected_move_engine = ExpectedMoveEngine()
    expected_move_result = expected_move_engine.run(
        spot=analytics.spot,
        implied_volatility_percent=analytics.atm_iv,
        days_to_expiry=analytics.nearest_expiry.days_to_expiry,
        context=CalculationContext(
            input_snapshot_id=snapshot_id,
            as_of=as_of,
            engine_version=expected_move_engine.engine_version,
            methodology_version=expected_move_engine.methodology_version,
        ),
    )
    pcr = pcr_result.output
    max_pain = max_pain_result.output
    expected_move = expected_move_result.output
    executions = [
        FNOEngineExecutionDTO(
            engine_name=result.engine_name,
            engine_version=result.engine_version,
            methodology_version=result.methodology_version,
            input_snapshot_id=result.input_snapshot_id,
            output_hash=result.output_hash,
            latency_ms=result.latency_ms,
        )
        for result in (pcr_result, max_pain_result, expected_move_result)
    ]

    positioning = analytics.nearest_expiry.positioning.model_copy(
        update={
            "oi_pcr": pcr.open_interest_pcr,
            "volume_pcr": pcr.volume_pcr,
            "max_pain": max_pain.max_pain,
            "expected_move": expected_move.expected_move,
        }
    )
    nearest_expiry = analytics.nearest_expiry.model_copy(
        update={"positioning": positioning}
    )
    composed = analytics.model_copy(
        update={
            "oi_pcr": pcr.open_interest_pcr,
            "volume_pcr": pcr.volume_pcr,
            "max_pain": max_pain.max_pain,
            "expected_move": expected_move.expected_move,
            "nearest_expiry": nearest_expiry,
            "observations": [
                *analytics.observations,
                "PCR, max pain, and expected move were recalculated from the canonical option chain.",
            ],
            "engine_executions": executions,
        }
    )
    gate = evaluate_fno_risk(composed)
    return composed.model_copy(
        update={
            "risk_flags": [*composed.risk_flags, *gate.risk_flags],
            "validation_status": (
                composed.validation_status
                if gate.actionable
                else ValidationStatus.INVALID
            ),
        }
    )
