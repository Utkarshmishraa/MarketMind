from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class FreshnessStatus(str, Enum):
    LIVE = "LIVE"
    RECENT = "RECENT"
    STALE = "STALE"
    VERY_STALE = "VERY_STALE"
    UNAVAILABLE = "UNAVAILABLE"


class ValidationStatus(str, Enum):
    VALID = "VALID"
    STALE = "STALE"
    INVALID = "INVALID"
    MISSING_REQUIRED_FIELDS = "MISSING_REQUIRED_FIELDS"


class CanonicalBaseDTO(BaseModel):
    source: str = Field(..., min_length=2, max_length=80)
    provider: str = Field(..., min_length=2, max_length=80)
    timestamp: str = Field(..., min_length=10)
    symbol: str = Field(..., min_length=1, max_length=40)
    freshness_ms: int | None = Field(default=None, ge=0)
    freshness_status: FreshnessStatus = FreshnessStatus.RECENT
    validation_status: ValidationStatus = ValidationStatus.VALID
    risk_flags: list[str] = Field(default_factory=list)

    @field_validator("timestamp")
    @classmethod
    def _validate_timestamp(cls, value: str) -> str:
        try:
            from datetime import datetime

            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:  # pragma: no cover - exercised by tests
            raise ValueError("timestamp must be ISO-8601 formatted") from exc
        return value

    @model_validator(mode="after")
    def _validate_required_contract(self) -> "CanonicalBaseDTO":
        if not self.source.strip():
            raise ValueError("source is required")
        if not self.provider.strip():
            raise ValueError("provider is required")
        if not self.symbol.strip():
            raise ValueError("symbol is required")
        if self.freshness_status != FreshnessStatus.UNAVAILABLE and self.freshness_ms is None:
            raise ValueError("freshness_ms is required for non-unavailable payloads")
        if self.freshness_status in {FreshnessStatus.STALE, FreshnessStatus.VERY_STALE}:
            self.validation_status = ValidationStatus.STALE
        return self


class SignalDTO(CanonicalBaseDTO):
    signal: str = Field(..., min_length=2, max_length=16)
    confidence: float = Field(..., ge=0.0, le=1.0)
    action: str | None = Field(default=None, max_length=32)


class MarketSnapshotDTO(CanonicalBaseDTO):
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    ltp: float | None = None
    volume: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _validate_snapshot_fields(self) -> "MarketSnapshotDTO":
        if self.freshness_status == FreshnessStatus.UNAVAILABLE:
            return self
        if all(value is None for value in (self.open, self.high, self.low, self.close, self.ltp)):
            raise ValueError("MarketSnapshotDTO requires at least one price field")
        return self


class NewsItemDTO(CanonicalBaseDTO):
    id: str = Field(..., min_length=1, max_length=120)
    title: str = Field(..., min_length=1, max_length=240)
    summary: str = Field(..., min_length=1, max_length=10000)
    url: str | None = Field(default=None, max_length=2000)
    published_at: str | None = Field(default=None, min_length=10, max_length=80)
    sentiment: Literal["positive", "neutral", "negative"] | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)


class ResearchItemDTO(CanonicalBaseDTO):
    id: str = Field(..., min_length=1, max_length=120)
    title: str = Field(..., min_length=1, max_length=240)
    summary: str = Field(..., min_length=1, max_length=10000)
    category: str = Field(default="research", min_length=2, max_length=80)
    confidence: float = Field(..., ge=0.0, le=1.0)
    url: str | None = Field(default=None, max_length=2000)


class RiskVerdictDTO(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)
    source: str = Field(..., min_length=2, max_length=80)
    provider: str = Field(..., min_length=2, max_length=80)
    timestamp: str = Field(..., min_length=10)
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    triggered_rules: list[str] = Field(default_factory=list)
    rationale: str = Field(..., min_length=5, max_length=2000)
    risk_flags: list[str] = Field(default_factory=list)
    freshness_ms: int | None = Field(default=None, ge=0)
    freshness_status: FreshnessStatus = FreshnessStatus.RECENT
    validation_status: ValidationStatus = ValidationStatus.VALID

    @field_validator("timestamp")
    @classmethod
    def _validate_timestamp(cls, value: str) -> str:
        try:
            from datetime import datetime

            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:  # pragma: no cover - exercised by tests
            raise ValueError("timestamp must be ISO-8601 formatted") from exc
        return value

    @model_validator(mode="after")
    def _validate_risk_contract(self) -> "RiskVerdictDTO":
        if not self.symbol.strip():
            raise ValueError("symbol is required")
        if not self.rationale.strip():
            raise ValueError("rationale is required")
        if self.freshness_status != FreshnessStatus.UNAVAILABLE and self.freshness_ms is None:
            raise ValueError("freshness_ms is required for non-unavailable payloads")
        if self.freshness_status in {FreshnessStatus.STALE, FreshnessStatus.VERY_STALE}:
            self.validation_status = ValidationStatus.STALE
        return self


class OpportunityDTO(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=40)
    source: str = Field(..., min_length=2, max_length=80)
    provider: str = Field(..., min_length=2, max_length=80)
    timestamp: str = Field(..., min_length=10)
    generated_at: str = Field(..., min_length=10)
    decision: Literal["BUY", "SELL", "HOLD", "REJECTED"]
    signal: SignalDTO
    confidence: float = Field(..., ge=0.0, le=1.0)
    risk_verdict: RiskVerdictDTO
    market_context: MarketSnapshotDTO
    news_context: list[NewsItemDTO] = Field(default_factory=list)
    research_context: list[ResearchItemDTO] = Field(default_factory=list)
    freshness_ms: int | None = Field(default=None, ge=0)
    freshness_status: FreshnessStatus = FreshnessStatus.RECENT
    validation_status: ValidationStatus = ValidationStatus.VALID
    risk_flags: list[str] = Field(default_factory=list)

    @field_validator("timestamp", "generated_at")
    @classmethod
    def _validate_opportunity_timestamp(cls, value: str) -> str:
        try:
            from datetime import datetime

            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be ISO-8601 formatted") from exc
        return value

    @model_validator(mode="after")
    def _validate_opportunity_contract(self) -> "OpportunityDTO":
        if self.market_context.symbol != self.symbol:
            raise ValueError("market context symbol must match opportunity symbol")
        if self.signal.symbol != self.symbol:
            raise ValueError("signal symbol must match opportunity symbol")
        if self.risk_verdict.symbol != self.symbol:
            raise ValueError("risk verdict symbol must match opportunity symbol")
        if any(item.symbol != self.symbol for item in self.news_context):
            raise ValueError("news context symbols must match opportunity symbol")
        if any(item.symbol != self.symbol for item in self.research_context):
            raise ValueError("research context symbols must match opportunity symbol")
        if self.freshness_status in {FreshnessStatus.STALE, FreshnessStatus.VERY_STALE}:
            self.validation_status = ValidationStatus.STALE
        return self


__all__ = [
    "CanonicalBaseDTO",
    "FreshnessStatus",
    "MarketSnapshotDTO",
    "NewsItemDTO",
    "OpportunityDTO",
    "ResearchItemDTO",
    "RiskVerdictDTO",
    "SignalDTO",
    "ValidationStatus",
]
