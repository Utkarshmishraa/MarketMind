from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class Recommendation(BaseModel):
    priority: str
    reason: str
    confidence: float
    risk: str
    financial_impact: str
    suggested_action: str
    deadline: str


class Verification(BaseModel):
    verified: bool
    sources: List[str]
    sourceCount: int
    clusterSize: int


class AiPreview(BaseModel):
    model: str
    runId: str
    keyTakeaways: List[str]


class NewsReport(BaseModel):
    """T-3099: one outlet's report of a story; `summary` is its own text, empty when its feed gave only the headline."""
    id: str | None = None
    title: str
    publisher: str = ""
    url: str | None = None
    publishedAt: str = ""
    summary: str = ""


class NewsItem(BaseModel):
    id: str
    title: str
    description: str
    source: str
    url: str | None = None
    publishedAt: str
    signal: str
    confidence: float | None = None
    indiaImpact: List[Dict[str, str]] = []
    tickers: List[str]
    region: str
    marketCapBucket: str
    sectors: List[str]
    macroFactors: List[str]
    verification: Verification
    rankScore: float
    whyThisCall: str
    aiPreview: AiPreview
    # T-1158: citation fields of ai's news contract (aiad.news.v1); absent on stories from the old server store
    dedupKey: str | None = None
    sourceId: str | None = None
    ingestedAt: str | None = None
    # T-3099: the reports grouped into this story; detail SOURCE_TEXT or HEADLINE_ONLY (None: from the old server store)
    publisher: str | None = None
    detail: str | None = None
    firstReportedAt: str | None = None
    reportCount: int = 1
    reports: List[NewsReport] = []
    # T-3611 step 8: the story's marks from ai (None: from the old server store, or ai gave none)
    marks: Dict[str, Any] | None = None
    # T-3738: which company the story is about, ai's one resolver (aiad.news.entities): {status, symbol, companies,
    # list_article}; None from the old server store
    entity: Dict[str, Any] | None = None


class NewsPage(BaseModel):
    offset: int
    limit: int
    returned: int
    hasMore: bool
    nextOffset: int | None


class MarketMoodFactor(BaseModel):
    factor: str
    count: int


class MarketMood(BaseModel):
    bias: str
    topFactors: List[MarketMoodFactor]


class Ingestion(BaseModel):
    sourceCount: int
    totalRawFetched: int
    dedupeMode: str
    errors: List[Dict[str, Any]]
    refreshing: bool = False
    activeSources: int = 0
    sourcesCompleted: int = 0
    refreshElapsedSeconds: float = 0
    sources: List[Dict[str, Any]] = []   # T-3609: each official / publisher feed's health (news_reader.source_health)
    namesNote: Optional[str] = None      # T-3837: the company names for story matching are not current (ai's note)


class NewsFreshness(BaseModel):
    """T-1159: where the page came from. status OK | STALE; source aiad | server-store (the old store, read-only)."""
    status: str
    source: str
    reason: str | None = None
    asOf: str | None = None
    contract: str | None = None  # aiad.news.v1 when the page came from ai


class NewsListResponse(BaseModel):
    items: List[NewsItem]
    total: int
    reportsTotal: int = 0     # T-3099: the stored reports behind `total` stories
    hiddenNotNews: int = 0    # T-3099: price pages, sport and film left out
    page: NewsPage
    marketMood: MarketMood
    ingestion: Ingestion
    supportedModels: List[str] = []  # AI models moved to ai (T-104); kept optional for old clients
    fetchedAt: str | None
    skippedInvalid: int = 0  # T-175: stories that did not fit the model (logged with the field errors)
    freshness: NewsFreshness | None = None  # T-1159: OK from ai, or STALE stored headlines when ai is off


class AiExplain(BaseModel):
    inSimpleWords: str
    whyThisSuggestion: str


class AiAnalysis(BaseModel):
    model: str
    runId: str
    thesis: str
    confidenceRationale: str
    keyTakeaways: List[str]
    riskFlags: List[str]
    explain: AiExplain


class FullSpec(BaseModel):
    objective: str
    pipeline: List[str]
    localModel: str
    supportedModels: List[str] = []  # AI models moved to ai (T-104); kept optional for old clients
    sourceConsensus: Verification


class NewsDetailResponse(NewsItem):
    aiAnalysis: AiAnalysis
    fullSpec: FullSpec
    recommendation: Recommendation
