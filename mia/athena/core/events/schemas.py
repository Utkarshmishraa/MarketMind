from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class AthenaEvent(BaseModel):
    event_type: str
    sender: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    correlation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class TransactionCreatedEvent(AthenaEvent):
    event_type: str = "TransactionCreated"


class PortfolioUpdatedEvent(AthenaEvent):
    event_type: str = "PortfolioUpdated"


class MarketIngestedEvent(AthenaEvent):
    event_type: str = "MarketIngested"


class RecommendationPublishedEvent(AthenaEvent):
    event_type: str = "RecommendationPublished"
