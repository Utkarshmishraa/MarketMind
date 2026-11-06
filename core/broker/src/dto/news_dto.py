from typing import Any, Dict, List

from pydantic import BaseModel


class Story(BaseModel):
    id: str
    title: str
    description: str = ""
    source: str = ""
    publishedAt: str = ""


class DedupeRequest(BaseModel):
    stories: List[Story]
    title_similarity_threshold: float = 0.72


class DedupeCluster(BaseModel):
    clusterId: str
    representativeId: str
    storyIds: List[str]
    sourceCount: int


class DedupeResponse(BaseModel):
    clusters: List[DedupeCluster]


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
    # T-2151: AIAD's AI summary of the story, labelled with its provider; status NOT_SUMMARISED_YET (summary None)
    # until the after-close news_summaries job has written one. Stories from the old server store keep the defaults.
    status: str = "NOT_SUMMARISED_YET"
    provider: str | None = None
    summary: str | None = None
    summarisedAt: str | None = None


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
    # T-1158: citation fields of AIAD's news contract (aiad.news.v1); absent on stories from the old server store
    dedupKey: str | None = None
    sourceId: str | None = None
    ingestedAt: str | None = None
    # T-3099: the reports grouped into this story; detail SOURCE_TEXT or HEADLINE_ONLY (None: from the old server store)
    publisher: str | None = None
    detail: str | None = None
    firstReportedAt: str | None = None
    reportCount: int = 1
    reports: List[NewsReport] = []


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


class NewsFreshness(BaseModel):
    """T-1159: where the page came from. status OK | STALE; source aiad | server-store (the old store, read-only)."""
    status: str
    source: str
    reason: str | None = None
    asOf: str | None = None
    contract: str | None = None  # aiad.news.v1 when the page came from AIAD


class NewsListResponse(BaseModel):
    items: List[NewsItem]
    total: int
    reportsTotal: int = 0     # T-3099: the stored reports behind `total` stories
    hiddenNotNews: int = 0    # T-3099: price pages, sport and film left out
    page: NewsPage
    marketMood: MarketMood
    ingestion: Ingestion
    supportedModels: List[str] = []  # AI models moved to AIAD (T-104); kept optional for old clients
    fetchedAt: str | None
    skippedInvalid: int = 0  # T-175: stories that did not fit the model (logged with the field errors)
    freshness: NewsFreshness | None = None  # T-1159: OK from AIAD, or STALE stored headlines when AIAD is off


class AiExplain(BaseModel):
    inSimpleWords: str
    whyThisSuggestion: str


class AiAnalysis(BaseModel):
    model: str
    provider: str | None = None   # T-2151: who wrote `summary` (None with model NOT_RUN: not summarised yet)
    summary: str | None = None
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
    supportedModels: List[str] = []  # AI models moved to AIAD (T-104); kept optional for old clients
    sourceConsensus: Verification


class NewsDetailResponse(NewsItem):
    aiAnalysis: AiAnalysis
    fullSpec: FullSpec
    recommendation: Recommendation
