from pydantic import BaseModel

from src.dto.ai_insight_dto import AIInsightCardDTO


class ConsolidatedNewsCardDTO(AIInsightCardDTO):
    pass


class StockDeepDiveDTO(BaseModel):
    ticker: str
    thesis: str
    sentiment: str
    confidence: float
    storyCount: int = 0
    keyDrivers: list[str]
    riskFlags: list[str]
    correlatedHeadlines: list[str]
    technicalSummary: str
    generatedAt: str
