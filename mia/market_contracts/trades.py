"""Canonical immutable purchased-option setup and observation contracts."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EquityIdea(BaseModel):
    """Approved equity (cash-market) idea handed off to the Trade Tracker for monitoring."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    idea_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9&.-]+$")
    side: Literal["BUY", "SELL"]
    horizon: str = Field(min_length=1)
    entry: float = Field(gt=0, allow_inf_nan=False)
    stop: float = Field(gt=0, allow_inf_nan=False)
    targets: list[float] = Field(min_length=1)
    triggered_at: datetime
    # T-2134: no `mode` (the retired PAPER / ALERT trading mode, T-2122); every equity idea needs a LIVE quote
    instrument_token: int = Field(gt=0)
    score: float | None = None
    reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_levels(self):
        if self.side == "BUY" and not self.stop < self.entry:
            raise ValueError("BUY equity idea: stop must be below entry")
        if self.side == "SELL" and not self.stop > self.entry:
            raise ValueError("SELL equity idea: stop must be above entry")
        if self.triggered_at.tzinfo is None or self.triggered_at.utcoffset() is None:
            raise ValueError("triggered_at requires a timezone")
        return self


class TrackedSetup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    trade_id: str = Field(min_length=1)
    forecast_id: str = Field(min_length=1)
    decision_id: str = Field(min_length=1)
    underlying: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9&.-]+$")
    strike: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    provider_symbol: str = Field(min_length=1)
    instrument_token: str = Field(min_length=1)
    option_type: Literal["CE", "PE"]
    expiry: datetime
    triggered_at: datetime
    entry: float = Field(gt=0, allow_inf_nan=False)
    stop: float = Field(gt=0, allow_inf_nan=False)
    target_1: float = Field(gt=0, allow_inf_nan=False)
    target_2: float = Field(gt=0, allow_inf_nan=False)
    underlying_invalidation: float = Field(gt=0, allow_inf_nan=False)
    lot_size: int = Field(gt=0)
    # T-2122: PAPER only. The ALERT hand-off (orchestrator/handoff.py, unreachable since T-409) is deleted.
    mode: Literal["PAPER"]

    @model_validator(mode="after")
    def validate_levels(self):
        if not self.stop < self.entry < self.target_1 <= self.target_2:
            raise ValueError("Purchased-option levels must satisfy stop < entry < target1 <= target2")
        for value in (self.expiry, self.triggered_at):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Timestamps require a timezone")
        if self.expiry <= self.triggered_at:
            raise ValueError("Contract expired at trigger time")
        return self


class PriceObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1)
    observed_at: datetime
    instrument_token: str
    provider_symbol: str
    underlying: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9&.-]+$")
    premium: float = Field(gt=0, allow_inf_nan=False)
    spot: float = Field(gt=0, allow_inf_nan=False)
    quality: Literal["VALID", "STALE", "DISCONNECTED"]
    mode: Literal["LIVE", "REPLAY", "SIMULATED"]
