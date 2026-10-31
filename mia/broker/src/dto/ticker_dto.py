from __future__ import annotations

from pydantic import BaseModel


class TickerUniverseItemDTO(BaseModel):
    relevanceScore: float
    symbol: str
    companyName: str
    sector: str = "Others"
    exchange: str
    active: bool
    inWatchlist: bool = False
    isTracked: bool = False
    lastAnalyzedAt: str | None = None
    lastSignal: str
    lastConfidence: float
    lastEventAt: str | None = None
    lastGateStatus: str = ""
    lastRejectionReason: str = ""
    currentPrice: float | None = None
    dayHigh: float | None = None
    dayLow: float | None = None
    dayChangePct: float | None = None
    high52w: float | None = None
    low52w: float | None = None
    support: float | None = None
    resistance: float | None = None
    liquidityScore: int | None = None
    tradabilityClass: str | None = None
    investabilityClass: str | None = None
    liquidityStars: int | None = None
    exitRisk: int | None = None
    adtvCr: float | None = None
    dataSource: str = "missing"
    updatedAt: str
    isPendingRescan: bool = False


class TickerUniverseResponseDTO(BaseModel):
    items: list[TickerUniverseItemDTO]
    total: int
    offset: int
    limit: int


class TickerAlertDTO(BaseModel):
    id: int
    symbol: str
    sector: str = "Others"
    alertType: str
    severity: str
    signal: str
    confidence: float
    message: str
    eventAt: str | None = None
    createdAt: str
    companyName: str = ""
    exchange: str = ""
    isTracked: bool = False
    inWatchlist: bool = False
    currentPrice: float | None = None
    dayHigh: float | None = None
    dayLow: float | None = None
    dayChangePct: float | None = None
    high52w: float | None = None
    low52w: float | None = None
    support: float | None = None
    resistance: float | None = None
    lastAnalyzedAt: str | None = None
    currentSignal: str = ""
    currentConfidence: float = 0.0
    currentGateStatus: str = ""
    isInvalidated: bool = False
    backtestSupport: dict | None = None
    liquidityStars: int | None = None
    tradabilityClass: str | None = None
    liquidityScore: float | None = None


class TickerAlertsResponseDTO(BaseModel):
    items: list[TickerAlertDTO]
    count: int


class TickerScanRunDTO(BaseModel):
    startedAt: str
    finishedAt: str
    symbolsScanned: int
    alertsCreated: int
    source: str


class TickerScanStatusDTO(BaseModel):
    running: bool
    scannerRunning: bool = False
    symbolsProcessed: int = 0
    symbolsTotal: int = 0
    progressPct: float = 0.0
    resumeFrom: int = 0
    lastRunAt: str | None = None
    nextRunAt: str | None = None
    lastDurationMs: int
    lastError: str | None = None
    phase: str = "idle"
    currentSymbol: str | None = None
    blockedSymbols: list[str] = []
    activeTickers: int
    scanUniverseTickers: int = 0
    exchangeCounts: dict[str, int] = {}
    gateStatusCounts: dict[str, int] = {}
    rejectedTickers: int = 0
    downgradedTickers: int = 0
    totalAlerts: int
    lastRun: TickerScanRunDTO | None = None
    intervalSeconds: int


class TickerScanTriggerResponseDTO(BaseModel):
    accepted: bool = True
    running: bool = False
    message: str = ""
    symbolsScanned: int
    alertsCreated: int
    durationMs: int
    source: str


class TickerUniverseSyncResponseDTO(BaseModel):
    active: int
    nse: int = 0
    bse: int = 0
    sme: int = 0
    total: int
    source: str


class TickerWatchlistItemDTO(BaseModel):
    symbol: str
    companyName: str
    exchange: str = ""
    source: str = "manual"
    createdAt: str
    updatedAt: str
    trackedByPortfolio: bool = False


class TickerWatchlistResponseDTO(BaseModel):
    items: list[TickerWatchlistItemDTO]
    count: int


class TickerWatchlistMutationResponseDTO(TickerWatchlistResponseDTO):
    symbol: str
    added: bool = False
    removed: bool = False
