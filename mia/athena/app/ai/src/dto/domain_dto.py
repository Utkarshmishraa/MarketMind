from typing import Dict, List

from pydantic import BaseModel


class SourceHealth(BaseModel):
    sourceId: str
    source: str
    region: str
    ok: bool
    totalFetched: int


class LedgerSummary(BaseModel):
    records: int
    feedSources: int
    lowConfidence: int
    avgConfidence: float


class LedgerMaintenanceResponse(BaseModel):
    summary: LedgerSummary
    sources: List[SourceHealth]
    errors: List[dict]
    fetchedAt: str | None


class OrderRow(BaseModel):
    id: str
    title: str
    action: str
    priority: str
    confidence: float
    suggestedAction: str
    sourceCount: int
    reason: str


class OrdersSummary(BaseModel):
    tracked: int
    buy: int
    sell: int
    watch: int


class OrdersResponse(BaseModel):
    summary: OrdersSummary
    orders: List[OrderRow]
    fetchedAt: str | None


class PortfolioRow(BaseModel):
    id: str
    instrument: str
    rank: float
    signal: str
    confidence: float
    risk: str
    financialImpact: str


class PortfolioSummary(BaseModel):
    bias: str
    tracked: int
    buy: int
    sell: int
    hold: int


class PortfolioResponse(BaseModel):
    summary: PortfolioSummary
    signalDistribution: Dict[str, int]
    positions: List[PortfolioRow]
    fetchedAt: str | None


class AuditStory(BaseModel):
    id: str
    title: str
    sourceCount: int
    clusterSize: int
    confidence: float
    signal: str
    reason: str


class AuditSummary(BaseModel):
    avgVerificationSources: float
    duplicateCompressionPct: int
    activeSourceFeeds: int
    weakStories: int


class AuditResponse(BaseModel):
    summary: AuditSummary
    sourceHealth: List[SourceHealth]
    weakStories: List[AuditStory]
    fetchedAt: str | None


class SettingItem(BaseModel):
    key: str
    value: str


class SettingsSummary(BaseModel):
    service: str
    port: int
    scheduler: str
    gpu: str = "Managed by AIAD"  # hardware detection moved to AIAD (T-104)
    npu: str = "Managed by AIAD"
    dbSizeBytes: int


class SettingsResponse(BaseModel):
    summary: SettingsSummary
    supportedModels: List[str] = []  # AI models moved to AIAD (T-104); kept optional for old clients
    settings: List[SettingItem]
    fetchedAt: str | None
