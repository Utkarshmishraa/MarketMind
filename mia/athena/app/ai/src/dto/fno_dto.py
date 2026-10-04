from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .canonical_contracts import (
    CanonicalBaseDTO,
    FreshnessStatus,
    ValidationStatus,
)


class FNOContractDTO(BaseModel):
    underlying: str = Field(..., min_length=1, max_length=40)
    instrument_type: Literal["INDEX", "STOCK"]
    expiry: str = Field(..., min_length=10, max_length=40)
    strike: float = Field(..., gt=0)
    option_type: Literal["CE", "PE"]
    contract_size: int = Field(..., gt=0)


class FNOQuoteDTO(BaseModel):
    ltp: float = Field(..., ge=0)
    bid: float | None = Field(default=None, ge=0)
    ask: float | None = Field(default=None, ge=0)
    volume: int = Field(default=0, ge=0)
    open_interest: int = Field(default=0, ge=0)
    open_interest_change: int = 0

    @model_validator(mode="after")
    def _validate_market(self) -> "FNOQuoteDTO":
        if self.bid is not None and self.ask is not None and self.bid > self.ask:
            raise ValueError("bid cannot exceed ask")
        return self


class FNOGreeksDTO(BaseModel):
    delta: float = Field(..., ge=-1, le=1)
    gamma: float = Field(..., ge=0)
    theta: float
    vega: float = Field(..., ge=0)
    rho: float


class FNOVolatilityDTO(BaseModel):
    implied_volatility: float = Field(..., ge=0)
    iv_rank: float | None = Field(default=None, ge=0, le=100)
    iv_percentile: float | None = Field(default=None, ge=0, le=100)


class FNOOptionDTO(BaseModel):
    contract: FNOContractDTO
    quote: FNOQuoteDTO
    greeks: FNOGreeksDTO
    volatility: FNOVolatilityDTO


class FNOPositioningDTO(BaseModel):
    oi_pcr: float = Field(..., ge=0)
    volume_pcr: float = Field(..., ge=0)
    call_wall: float = Field(..., gt=0)
    put_wall: float = Field(..., gt=0)
    max_pain: float = Field(..., gt=0)
    expected_move: float = Field(..., ge=0)


class FNOExpiryAnalyticsDTO(BaseModel):
    expiry: str = Field(..., min_length=10, max_length=40)
    days_to_expiry: int = Field(..., ge=0)
    spot: float = Field(..., gt=0)
    atm_strike: float = Field(..., gt=0)
    atm_iv: float = Field(..., ge=0)
    positioning: FNOPositioningDTO


class FNOFuturesAnalyticsDTO(BaseModel):
    spot: float = Field(..., gt=0)
    futures_price: float = Field(..., gt=0)
    basis: float
    basis_percent: float
    open_interest: int = Field(..., ge=0)
    open_interest_change: int
    price_change_percent: float
    buildup: Literal[
        "LONG_BUILDUP",
        "SHORT_BUILDUP",
        "SHORT_COVERING",
        "LONG_UNWINDING",
        "NEUTRAL",
    ]


class FNOIVSkewDTO(BaseModel):
    put_25_delta_iv: float = Field(..., ge=0)
    call_25_delta_iv: float = Field(..., ge=0)
    put_skew: float
    call_skew: float
    risk_reversal_25d: float
    butterfly_25d: float = Field(..., ge=0)


class FNOTermStructurePointDTO(BaseModel):
    expiry: str = Field(..., min_length=10, max_length=40)
    days_to_expiry: int = Field(..., ge=0)
    atm_iv: float = Field(..., ge=0)


class FNOUnusualActivityDTO(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)
    strike: float = Field(..., gt=0)
    option_type: Literal["CE", "PE"]
    evidence: list[
        Literal["UNUSUAL_VOLUME", "UNUSUAL_OI_CHANGE", "IV_SPIKE", "IV_CRUSH"]
    ] = Field(..., min_length=1)
    volume_multiple: float = Field(..., gt=0)
    open_interest_change_percent: float
    implied_volatility_change: float


class FNOOIMigrationDTO(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)
    option_type: Literal["CE", "PE"]
    previous_strike: float = Field(..., gt=0)
    current_strike: float = Field(..., gt=0)
    direction: Literal["UP", "DOWN", "UNCHANGED"]
    observation: str = Field(..., min_length=5, max_length=240)


class FNOEngineExecutionDTO(BaseModel):
    engine_name: str = Field(..., min_length=1, max_length=80)
    engine_version: str = Field(..., min_length=1, max_length=40)
    methodology_version: str = Field(..., min_length=1, max_length=40)
    input_snapshot_id: str = Field(..., min_length=1, max_length=200)
    output_hash: str = Field(..., min_length=64, max_length=64)
    latency_ms: float = Field(..., ge=0)


class FNOAnalyticsDTO(CanonicalBaseDTO):
    spot: float = Field(..., gt=0)
    india_vix: float = Field(..., ge=0)
    atm_iv: float = Field(..., ge=0)
    oi_pcr: float = Field(..., ge=0)
    volume_pcr: float = Field(..., ge=0)
    max_pain: float = Field(..., gt=0)
    expected_move: float = Field(..., ge=0)
    call_wall: float = Field(..., gt=0)
    put_wall: float = Field(..., gt=0)
    nearest_expiry: FNOExpiryAnalyticsDTO
    futures: FNOFuturesAnalyticsDTO | None = None
    iv_skew: FNOIVSkewDTO | None = None
    term_structure: list[FNOTermStructurePointDTO] = Field(default_factory=list)
    expiry_comparison: list[FNOExpiryAnalyticsDTO] = Field(default_factory=list)
    unusual_activity: list[FNOUnusualActivityDTO] = Field(default_factory=list)
    oi_migrations: list[FNOOIMigrationDTO] = Field(default_factory=list)
    option_chain: list[FNOOptionDTO] = Field(default_factory=list)
    observations: list[str] = Field(default_factory=list)
    engine_executions: list[FNOEngineExecutionDTO] = Field(default_factory=list)


__all__ = [
    "FNOAnalyticsDTO",
    "FNOContractDTO",
    "FNOExpiryAnalyticsDTO",
    "FNOEngineExecutionDTO",
    "FNOFuturesAnalyticsDTO",
    "FNOGreeksDTO",
    "FNOIVSkewDTO",
    "FNOOIMigrationDTO",
    "FNOOptionDTO",
    "FNOPositioningDTO",
    "FNOQuoteDTO",
    "FNOTermStructurePointDTO",
    "FNOUnusualActivityDTO",
    "FNOVolatilityDTO",
]
