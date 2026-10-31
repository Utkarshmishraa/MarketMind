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
    symbol: str
    quantity: float | None = None
    avgPrice: float | None = None
    ltp: float | None = None
    pnl: float | None = None
    dataComplete: bool = False


class PortfolioResponse(BaseModel):
    """T-436: holdings from the last Kite sync (status OK / EMPTY / UNAVAILABLE with reason), never news."""
    status: str
    reason: str | None = None
    source: str | None = None
    positions: List[PortfolioRow]
    fetchedAt: str | None = None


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
    gpu: str = "Managed by the AI service"  # hardware detection moved to AI service (T-104)
    npu: str = "Managed by the AI service"
    dbSizeBytes: int


class SettingsResponse(BaseModel):
    summary: SettingsSummary
    supportedModels: List[str] = []  # AI models moved to AIAD (T-104); kept optional for old clients
    settings: List[SettingItem]
    fetchedAt: str | None
