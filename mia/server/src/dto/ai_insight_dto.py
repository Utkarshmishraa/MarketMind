from typing import Annotated, Literal, Union

from pydantic import BaseModel, Discriminator, Field, Tag


class NewsInsightDetailDTO(BaseModel):
    ticker: str
    sentiment: Literal["positive", "neutral", "negative"]
    keyDrivers: list[str]
    riskFlags: list[str]


class FinanceInsightDetailDTO(BaseModel):
    accountId: str
    allocationSummary: str
    forecastWindowDays: int
    forecastDelta: float


class PortfolioInsightDetailDTO(BaseModel):
    accountBroker: str
    concentrationRisk: str
    sectorExposureSummary: str
    pnlCommentary: str


def _detail_discriminator(v: object) -> str | None:
    """Resolve the union variant from the parent card's moduleTag or from the
    detail dict's own keys so Pydantic picks the right type in one shot."""
    if isinstance(v, dict):
        # Direct match on an explicit 'kind' field (future-proof)
        if "kind" in v:
            return str(v["kind"])
        # Infer from the unique required fields of each variant
        if "ticker" in v:
            return "news"
        if "accountId" in v:
            return "finance"
        if "accountBroker" in v:
            return "portfolio"
    if isinstance(v, NewsInsightDetailDTO):
        return "news"
    if isinstance(v, FinanceInsightDetailDTO):
        return "finance"
    if isinstance(v, PortfolioInsightDetailDTO):
        return "portfolio"
    return None


InsightDetailDTO = Annotated[
    Union[
        Annotated[NewsInsightDetailDTO, Tag("news")],
        Annotated[FinanceInsightDetailDTO, Tag("finance")],
        Annotated[PortfolioInsightDetailDTO, Tag("portfolio")],
    ],
    Discriminator(_detail_discriminator),
]


class AIInsightCardDTO(BaseModel):
    id: str
    moduleTag: Literal["news", "finance", "portfolio"]
    title: str
    summary: str
    summaryParts: list[str] = []   # individual evidence sentences; populated on merge
    confidence: float
    sourceCount: int
    timestamp: str
    detail: InsightDetailDTO
