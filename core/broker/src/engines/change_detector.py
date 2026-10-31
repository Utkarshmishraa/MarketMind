from __future__ import annotations

from time import perf_counter

from pydantic import BaseModel, Field

from src.dto.fno_dto import FNOAnalyticsDTO

from .contracts import CalculationContext, EngineResult


class AnalyticsChange(BaseModel):
    field: str = Field(..., min_length=1)
    previous: float
    current: float
    delta: float
    direction: str = Field(..., min_length=1)


class ChangeDetectionResult(BaseModel):
    symbol: str = Field(..., min_length=1)
    changes: list[AnalyticsChange] = Field(default_factory=list)


class FNOChangeDetector:
    engine_name = "fno_change_detector"
    engine_version = "1.0.0"
    methodology_version = "1.0.0"

    def run(
        self,
        previous: FNOAnalyticsDTO,
        *,
        current: FNOAnalyticsDTO,
        context: CalculationContext,
    ) -> EngineResult[ChangeDetectionResult]:
        started = perf_counter()
        if previous.symbol != current.symbol:
            raise ValueError("change detection requires matching symbols")

        changes: list[AnalyticsChange] = []
        for field in ("spot", "india_vix", "atm_iv", "oi_pcr", "volume_pcr", "max_pain", "expected_move"):
            before = float(getattr(previous, field))
            after = float(getattr(current, field))
            if after == before:
                continue
            changes.append(
                AnalyticsChange(
                    field=field,
                    previous=before,
                    current=after,
                    delta=after - before,
                    direction="UP" if after > before else "DOWN",
                )
            )

        output = ChangeDetectionResult(symbol=current.symbol, changes=changes)
        return EngineResult.from_output(
            output=output,
            context=context,
            engine_name=self.engine_name,
            latency_ms=(perf_counter() - started) * 1000,
        )
