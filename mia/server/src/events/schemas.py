from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class ServerEvent(BaseModel):
    event_type: str
    sender: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    correlation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class TransactionCreatedEvent(ServerEvent):
    event_type: str = "TransactionCreated"


class PortfolioUpdatedEvent(ServerEvent):
    event_type: str = "PortfolioUpdated"


class MarketIngestedEvent(ServerEvent):
    event_type: str = "MarketIngested"


class RecommendationPublishedEvent(ServerEvent):
    event_type: str = "RecommendationPublished"
