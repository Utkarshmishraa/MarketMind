from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from src.contracts.boundary import ContractBoundary
from src.dto.canonical_contracts import (
    FreshnessStatus,
    NewsItemDTO,
    OpportunityDTO,
    ResearchItemDTO,
)


class OpportunityPipeline:
    """Deterministically normalize context, build signal/risk, and emit one DTO."""

    def run(
        self,
        *,
        market: Mapping[str, Any],
        news: Sequence[Mapping[str, Any]],
        research: Sequence[Mapping[str, Any]] = (),
        market_provider: str = "market-provider",
        news_provider: str = "news-provider",
        research_provider: str = "research-provider",
    ) -> OpportunityDTO:
        market_dto = ContractBoundary.adapt_market(market, provider=market_provider)
        news_dtos = [
            ContractBoundary.adapt_news(item, provider=news_provider)
            for item in news
        ]
        research_dtos = [
            ContractBoundary.adapt_research(item, provider=research_provider)
            for item in research
        ]

        if not news_dtos:
            raise ValueError("opportunity pipeline requires at least one news item")

        signal = ContractBoundary.build_signal(market_dto, news_dtos[0])
        risk = ContractBoundary.build_risk_verdict(signal)
        generated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        freshness_ms = min(
            [market_dto.freshness_ms or 0]
            + [item.freshness_ms or 0 for item in news_dtos]
            + [item.freshness_ms or 0 for item in research_dtos]
        )
        freshness_status = min(
            [market_dto.freshness_status]
            + [item.freshness_status for item in news_dtos]
            + [item.freshness_status for item in research_dtos],
            key=lambda status: (
                FreshnessStatus.LIVE,
                FreshnessStatus.RECENT,
                FreshnessStatus.STALE,
                FreshnessStatus.VERY_STALE,
                FreshnessStatus.UNAVAILABLE,
            ).index(status),
        )
        return OpportunityDTO(
            symbol=market_dto.symbol,
            source="opportunity-pipeline",
            provider="deterministic-pipeline",
            timestamp=market_dto.timestamp,
            generated_at=generated_at,
            decision=signal.signal if risk.severity != "CRITICAL" else "REJECTED",
            signal=signal,
            confidence=signal.confidence,
            risk_verdict=risk,
            market_context=market_dto,
            news_context=news_dtos,
            research_context=research_dtos,
            freshness_ms=freshness_ms,
            freshness_status=freshness_status,
            validation_status=signal.validation_status,
            risk_flags=sorted(
                set(market_dto.risk_flags)
                | set(signal.risk_flags)
                | set(risk.risk_flags)
            ),
        )
