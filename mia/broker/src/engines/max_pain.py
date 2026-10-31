from __future__ import annotations

from time import perf_counter
from typing import Sequence

from pydantic import BaseModel, Field

from src.dto.fno_dto import FNOOptionDTO

from .contracts import CalculationContext, EngineResult


class MaxPainResult(BaseModel):
    expiry: str = Field(..., min_length=1)
    max_pain: float = Field(..., gt=0)
    strikes_considered: int = Field(..., gt=0)
    methodology: str = "minimum aggregate option-holder intrinsic loss"


class MaxPainEngine:
    engine_name = "max_pain"
    engine_version = "1.0.0"
    methodology_version = "1.0.0"

    def run(
        self,
        input_data: Sequence[FNOOptionDTO],
        *,
        context: CalculationContext,
    ) -> EngineResult[MaxPainResult]:
        started = perf_counter()
        if not input_data:
            raise ValueError("max_pain requires at least one option")

        expiries = {option.contract.expiry for option in input_data}
        if len(expiries) != 1:
            raise ValueError("max_pain requires options from one expiry")

        strikes = sorted({option.contract.strike for option in input_data})
        losses = {
            candidate: sum(
                # D-011: payoff to the option HOLDER if the expiry settles at `candidate`: a call is worth
                # (settle - strike)+, a put (strike - settle)+. (The two were swapped before.)
                max(0.0, candidate - option.contract.strike) * option.quote.open_interest
                if option.contract.option_type == "CE"
                else max(0.0, option.contract.strike - candidate) * option.quote.open_interest
                for option in input_data
            )
            for candidate in strikes
        }
        max_pain = min(strikes, key=lambda strike: (losses[strike], strike))
        output = MaxPainResult(
            expiry=next(iter(expiries)),
            max_pain=max_pain,
            strikes_considered=len(strikes),
        )
        return EngineResult.from_output(
            output=output,
            context=context,
            engine_name=self.engine_name,
            latency_ms=(perf_counter() - started) * 1000,
        )
