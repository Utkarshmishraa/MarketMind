from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from src.dto.canonical_contracts import FreshnessStatus, ValidationStatus
from src.dto.fno_dto import FNOAnalyticsDTO


class FNORiskGateResult(BaseModel):
    symbol: str = Field(..., min_length=1)
    status: Literal["PASS", "BLOCKED"]
    actionable: bool
    rules: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


def evaluate_fno_risk(
    analytics: FNOAnalyticsDTO,
    *,
    max_freshness_ms: int = 30_000,
    min_total_open_interest: int = 100_000,
    min_total_volume: int = 100_000,
    max_spread_percent: float = 5.0,
) -> FNORiskGateResult:
    """Block actionable F&O interpretation when canonical data is unsafe."""

    rules: list[str] = []
    flags: list[str] = []
    if analytics.freshness_status in {
        FreshnessStatus.STALE,
        FreshnessStatus.VERY_STALE,
        FreshnessStatus.UNAVAILABLE,
    }:
        rules.append("freshness")
        flags.append(f"UNSAFE_FRESHNESS:{analytics.freshness_status.value}")
    elif analytics.freshness_ms is None or analytics.freshness_ms > max_freshness_ms:
        rules.append("freshness")
        flags.append("FRESHNESS_LIMIT_EXCEEDED")

    if analytics.validation_status != ValidationStatus.VALID:
        rules.append("validation")
        flags.append(f"INVALID_CONTRACT:{analytics.validation_status.value}")

    total_oi = sum(option.quote.open_interest for option in analytics.option_chain)
    total_volume = sum(option.quote.volume for option in analytics.option_chain)
    if total_oi < min_total_open_interest:
        rules.append("open_interest")
        flags.append("INSUFFICIENT_OPEN_INTEREST")
    if total_volume < min_total_volume:
        rules.append("volume")
        flags.append("INSUFFICIENT_VOLUME")

    spreads = [
        ((option.quote.ask - option.quote.bid) / option.quote.ltp) * 100
        for option in analytics.option_chain
        if option.quote.bid is not None and option.quote.ask is not None and option.quote.ltp > 0
    ]
    if spreads and max(spreads) > max_spread_percent:
        rules.append("spread")
        flags.append("WIDE_OPTION_SPREAD")

    return FNORiskGateResult(
        symbol=analytics.symbol,
        status="BLOCKED" if rules else "PASS",
        actionable=not rules,
        rules=rules,
        risk_flags=flags,
    )
