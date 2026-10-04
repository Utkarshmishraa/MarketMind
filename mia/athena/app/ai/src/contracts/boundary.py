from __future__ import annotations

from typing import Any, Mapping, Sequence

from src.contracts.adapters import (
    CanonicalMarketDataAdapter,
    CanonicalNewsAdapter,
    CanonicalResearchAdapter,
)
from src.dto.canonical_contracts import (
    FreshnessStatus,
    MarketSnapshotDTO,
    NewsItemDTO,
    ResearchItemDTO,
    RiskVerdictDTO,
    SignalDTO,
    ValidationStatus,
)


class ContractBoundary:
    @staticmethod
    def reject_if_stale(dto: Any) -> Any:
        status = getattr(dto, "validation_status", None)
        if status in {ValidationStatus.STALE, ValidationStatus.INVALID, ValidationStatus.MISSING_REQUIRED_FIELDS}:
            raise ValueError(f"contract validation rejected payload: {status.value}")
        return dto

    @staticmethod
    def adapt_market(raw_payload: Mapping[str, Any], *, provider: str = "market-provider") -> MarketSnapshotDTO:
        dto = CanonicalMarketDataAdapter(provider).normalize(raw_payload)
        return ContractBoundary.reject_if_stale(dto)

    @staticmethod
    def adapt_news(raw_payload: Mapping[str, Any], *, provider: str = "news-provider") -> NewsItemDTO:
        dto = CanonicalNewsAdapter(provider).normalize(raw_payload)
        return ContractBoundary.reject_if_stale(dto)

    @staticmethod
    def adapt_research(raw_payload: Mapping[str, Any], *, provider: str = "research-provider") -> ResearchItemDTO:
        dto = CanonicalResearchAdapter(provider).normalize(raw_payload)
        return ContractBoundary.reject_if_stale(dto)

    @staticmethod
    def build_signal(
        market: MarketSnapshotDTO,
        news: NewsItemDTO,
        *,
        signal: str = "BUY",
        confidence: float = 0.82,
        action: str | None = "accumulate",
        provider: str = "signal-engine",
    ) -> SignalDTO:
        ContractBoundary.reject_if_stale(market)
        ContractBoundary.reject_if_stale(news)

        dto = SignalDTO(
            source="contract-boundary",
            provider=provider,
            symbol=market.symbol,
            timestamp=market.timestamp,
            signal=signal,
            confidence=confidence,
            action=action,
            freshness_ms=min(
                market.freshness_ms if market.freshness_ms is not None else 0,
                news.freshness_ms if news.freshness_ms is not None else 0,
            ),
            freshness_status=FreshnessStatus.RECENT if market.freshness_status == FreshnessStatus.LIVE else market.freshness_status,
            risk_flags=sorted(set(market.risk_flags) | set(news.risk_flags)),
        )
        return ContractBoundary.reject_if_stale(dto)

    @staticmethod
    def build_risk_verdict(
        signal: SignalDTO,
        *,
        severity: str = "MEDIUM",
        triggered_rules: Sequence[str] | None = None,
        rationale: str | None = None,
        provider: str = "risk-engine",
    ) -> RiskVerdictDTO:
        ContractBoundary.reject_if_stale(signal)

        dto = RiskVerdictDTO(
            symbol=signal.symbol,
            source="contract-boundary",
            provider=provider,
            timestamp=signal.timestamp,
            severity=severity,
            triggered_rules=list(triggered_rules or ["signal-confidence", "news-freshness"]),
            rationale=rationale or "Signal and news context passed canonical validation checks.",
            risk_flags=signal.risk_flags,
            freshness_ms=signal.freshness_ms,
            freshness_status=signal.freshness_status,
            validation_status=signal.validation_status,
        )
        return ContractBoundary.reject_if_stale(dto)
