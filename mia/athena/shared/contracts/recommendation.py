from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class RecommendationPriority(str, Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class Recommendation(BaseModel):
    priority: RecommendationPriority = RecommendationPriority.medium
    reason: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    risk: str = Field(min_length=1)
    financial_impact: str = Field(min_length=1)
    suggested_action: str = Field(min_length=1)
    deadline: str = Field(min_length=1)
