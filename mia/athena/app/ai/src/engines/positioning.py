from __future__ import annotations

from math import sqrt
from time import perf_counter
from typing import Sequence

from pydantic import BaseModel, Field

from src.dto.fno_dto import FNOOptionDTO

from .contracts import CalculationContext, EngineResult


class PCRResult(BaseModel):
    expiry: str = Field(..., min_length=1)
    open_interest_pcr: float = Field(..., ge=0)
    volume_pcr: float = Field(..., ge=0)
    call_open_interest: int = Field(..., ge=0)
    put_open_interest: int = Field(..., ge=0)
    call_volume: int = Field(..., ge=0)
    put_volume: int = Field(..., ge=0)


class PCREngine:
    engine_name = "pcr"
    engine_version = "1.0.0"
    methodology_version = "1.0.0"

    def run(
        self,
        input_data: Sequence[FNOOptionDTO],
        *,
        context: CalculationContext,
    ) -> EngineResult[PCRResult]:
        started = perf_counter()
        if not input_data:
            raise ValueError("pcr requires at least one option")
        expiries = {option.contract.expiry for option in input_data}
        if len(expiries) != 1:
            raise ValueError("pcr requires options from one expiry")

        calls = [option for option in input_data if option.contract.option_type == "CE"]
        puts = [option for option in input_data if option.contract.option_type == "PE"]
        call_oi = sum(option.quote.open_interest for option in calls)
        put_oi = sum(option.quote.open_interest for option in puts)
        call_volume = sum(option.quote.volume for option in calls)
        put_volume = sum(option.quote.volume for option in puts)
        if call_oi == 0 or call_volume == 0:
            raise ValueError("pcr requires non-zero call open interest and volume")

        output = PCRResult(
            expiry=next(iter(expiries)),
            open_interest_pcr=put_oi / call_oi,
            volume_pcr=put_volume / call_volume,
            call_open_interest=call_oi,
            put_open_interest=put_oi,
            call_volume=call_volume,
            put_volume=put_volume,
        )
        return EngineResult.from_output(
            output=output,
            context=context,
            engine_name=self.engine_name,
            latency_ms=(perf_counter() - started) * 1000,
        )


class ExpectedMoveResult(BaseModel):
    spot: float = Field(..., gt=0)
    implied_volatility_percent: float = Field(..., ge=0)
    days_to_expiry: int = Field(..., ge=0)
    expected_move: float = Field(..., ge=0)
    lower_bound: float = Field(..., gt=0)
    upper_bound: float = Field(..., gt=0)


class ExpectedMoveEngine:
    engine_name = "expected_move"
    engine_version = "1.0.0"
    methodology_version = "1.0.0"

    def run(
        self,
        *,
        spot: float,
        implied_volatility_percent: float,
        days_to_expiry: int,
        context: CalculationContext,
    ) -> EngineResult[ExpectedMoveResult]:
        started = perf_counter()
        if spot <= 0:
            raise ValueError("expected_move requires positive spot")
        if implied_volatility_percent < 0:
            raise ValueError("expected_move requires non-negative IV")
        if days_to_expiry < 0:
            raise ValueError("expected_move requires non-negative days to expiry")

        expected_move = spot * (implied_volatility_percent / 100) * sqrt(days_to_expiry / 365)
        output = ExpectedMoveResult(
            spot=spot,
            implied_volatility_percent=implied_volatility_percent,
            days_to_expiry=days_to_expiry,
            expected_move=expected_move,
            lower_bound=max(0.01, spot - expected_move),
            upper_bound=spot + expected_move,
        )
        return EngineResult.from_output(
            output=output,
            context=context,
            engine_name=self.engine_name,
            latency_ms=(perf_counter() - started) * 1000,
        )
