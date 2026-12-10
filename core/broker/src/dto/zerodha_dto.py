from pydantic import BaseModel

from src.dto.ai_insight_dto import AIInsightCardDTO


class HoldingTechnicalDTO(BaseModel):
    trend: str
    trendScore: float
    momentumScore: float
    volatilityPct: float
    ma20: float
    ma50: float
    support: float
    resistance: float
    high52w: float
    low52w: float
    drawdownFromHighPct: float
    distanceFromSupportPct: float
    distanceToResistancePct: float
    avgVolume20D: float
    lastClose: float


class HoldingFundamentalDTO(BaseModel):
    exchange: str
    isin: str
    quantity: float
    avgPrice: float
    lastPrice: float
    pnl: float
    pnlPct: float
    portfolioWeightPct: float
    concentrationWeight: float
    liquidityNote: str
    valuationNote: str
    catalystNote: str
    riskFlags: list[str]


class HoldingInsightDTO(BaseModel):
    symbol: str
    title: str
    summary: str
    confidence: float
    sourceCount: int
    timestamp: str
    technical: HoldingTechnicalDTO
    fundamental: HoldingFundamentalDTO
    aiCommentary: str
    chartCommentary: str


class HoldingDTO(BaseModel):
    symbol: str
    quantity: float
    avgPrice: float
    ltp: float
    pnl: float
    dayChangePct: float | None = None   # T-1438: None = the broker sent no day change (never 0)
    sector: str
    exchange: str = ""
    instrumentToken: int | None = None
    isin: str = ""
    companyName: str = ""
    # T-2389: shares sold and not yet settled (Kite used_quantity), never counted in `quantity` (the shares held), and
    # the day they settle (None = sale day not in the captured fills: "sold, not settled yet")
    soldQuantity: float | None = None
    soldSettlesOn: str | None = None
    # the parts of `quantity` not yet delivered (T1) and pledged as collateral, so the page can say so
    t1Quantity: float | None = None
    pledgedQuantity: float | None = None
    # T-3396: on a read of one Kite account (?account=<id>): the account's id, label and role (book / tracked), and
    # whether Kite lists this holding in a running exchange auction (None = the auctions could not be read)
    accountId: str | None = None
    accountLabel: str | None = None
    accountRole: str | None = None
    inAuction: bool | None = None


class MutualFundDTO(BaseModel):
    symbol: str         # scheme code or short name
    fundName: str
    units: float
    navPrice: float
    currentValue: float
    pnl: float
    dayChangePct: float | None = None   # review 23 Oct: None = no day change sent (never 0)
    category: str = "Unknown"   # Equity / Debt / Hybrid / etc.
    broker: str = "zerodha"


class MutualFundInsightDTO(BaseModel):
    symbol: str
    fundName: str
    currentValue: float
    pnl: float
    pnlPct: float
    category: str
    commentary: str = ""


class PortfolioAnalysisDTO(BaseModel):
    concentrationRisk: str
    sectorExposure: list[dict]
    pnlCommentary: str
    insights: list[AIInsightCardDTO]
    holdingInsights: list[HoldingInsightDTO] = []
    mutualFunds: list[MutualFundDTO] = []
    mutualFundInsights: list[MutualFundInsightDTO] = []
    activeBroker: str = "zerodha"
    activeAccount: str = ""
    generatedAt: str
    aiTelemetry: dict = {}
