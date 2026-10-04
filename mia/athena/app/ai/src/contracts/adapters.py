from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Mapping

from src.dto.canonical_contracts import (
    FreshnessStatus,
    MarketSnapshotDTO,
    NewsItemDTO,
    ResearchItemDTO,
)
from src.core.numbers import finite_or


class MarketDataAdapter(ABC):
    def __init__(self, provider: str):
        self.provider = provider

    @property
    def source(self) -> str:
        return "market-data"

    @abstractmethod
    def normalize(self, payload: Mapping[str, Any]) -> MarketSnapshotDTO:
        raise NotImplementedError


class NewsAdapter(ABC):
    def __init__(self, provider: str):
        self.provider = provider

    @property
    def source(self) -> str:
        return "news-feed"

    @abstractmethod
    def normalize(self, payload: Mapping[str, Any]) -> NewsItemDTO:
        raise NotImplementedError


class ResearchAdapter(ABC):
    def __init__(self, provider: str):
        self.provider = provider

    @property
    def source(self) -> str:
        return "research-feed"

    @abstractmethod
    def normalize(self, payload: Mapping[str, Any]) -> ResearchItemDTO:
        raise NotImplementedError


class CanonicalMarketDataAdapter(MarketDataAdapter):
    def normalize(self, payload: Mapping[str, Any]) -> MarketSnapshotDTO:
        symbol = str(payload.get("symbol") or payload.get("ticker") or "").strip()
        timestamp = str(payload.get("timestamp") or payload.get("time") or "").strip()
        freshness_ms = payload.get("freshness_ms")
        freshness_status = payload.get("freshness_status", FreshnessStatus.LIVE)
        if isinstance(freshness_status, str):
            freshness_status = FreshnessStatus(freshness_status)

        return MarketSnapshotDTO(
            source=self.source,
            provider=self.provider,
            symbol=symbol,
            timestamp=timestamp,
            open=payload.get("open"),
            high=payload.get("high"),
            low=payload.get("low"),
            close=payload.get("close"),
            ltp=payload.get("ltp"),
            volume=payload.get("volume"),
            freshness_ms=freshness_ms,
            freshness_status=freshness_status,
            risk_flags=list(payload.get("risk_flags") or []),
        )


class CanonicalNewsAdapter(NewsAdapter):
    def normalize(self, payload: Mapping[str, Any]) -> NewsItemDTO:
        timestamp = str(payload.get("timestamp") or payload.get("published_at") or "").strip()
        freshness_ms = payload.get("freshness_ms")
        freshness_status = payload.get("freshness_status", FreshnessStatus.LIVE)
        if isinstance(freshness_status, str):
            freshness_status = FreshnessStatus(freshness_status)

        return NewsItemDTO(
            source=self.source,
            provider=self.provider,
            symbol=str(payload.get("symbol") or "").strip(),
            timestamp=timestamp,
            id=str(payload.get("id") or payload.get("news_id") or "news-item"),
            title=str(payload.get("title") or "").strip(),
            summary=str(payload.get("summary") or payload.get("description") or "").strip(),
            url=payload.get("url"),
            published_at=str(payload.get("published_at") or payload.get("timestamp") or ""),
            sentiment=payload.get("sentiment"),
            confidence=finite_or(payload.get("confidence"), 0.0),
            freshness_ms=freshness_ms,
            freshness_status=freshness_status,
            risk_flags=list(payload.get("risk_flags") or []),
        )


class CanonicalResearchAdapter(ResearchAdapter):
    def normalize(self, payload: Mapping[str, Any]) -> ResearchItemDTO:
        timestamp = str(payload.get("timestamp") or payload.get("published_at") or "").strip()
        freshness_ms = payload.get("freshness_ms")
        freshness_status = payload.get("freshness_status", FreshnessStatus.LIVE)
        if isinstance(freshness_status, str):
            freshness_status = FreshnessStatus(freshness_status)

        return ResearchItemDTO(
            source=self.source,
            provider=self.provider,
            symbol=str(payload.get("symbol") or "").strip(),
            timestamp=timestamp,
            id=str(payload.get("id") or payload.get("research_id") or "research-item"),
            title=str(payload.get("title") or "").strip(),
            summary=str(payload.get("summary") or payload.get("description") or "").strip(),
            category=str(payload.get("category") or "research").strip() or "research",
            confidence=finite_or(payload.get("confidence"), 0.0),
            freshness_ms=freshness_ms,
            freshness_status=freshness_status,
            risk_flags=list(payload.get("risk_flags") or []),
            url=payload.get("url"),
        )
