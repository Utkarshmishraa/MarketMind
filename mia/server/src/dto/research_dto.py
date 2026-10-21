from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ResearchIngestDocumentRequestDTO(BaseModel):
    sourceType: str = Field(default="exchange_filing", min_length=2, max_length=64)
    sourceName: str = Field(default="", max_length=120)
    sourceKey: str | None = Field(default=None, max_length=180)
    title: str = Field(min_length=3, max_length=260)
    body: str | None = Field(default=None, max_length=250000)
    url: str | None = Field(default=None, max_length=2000)
    publishedAt: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchIngestDocumentResponseDTO(BaseModel):
    symbol: str
    documentId: str
    chunkCount: int
    updated: bool
    indexedAt: str
    summary: str
    entityFacts: dict[str, Any]
    warnings: list[str] = Field(default_factory=list)


class ResearchCompanyProfileUpsertRequestDTO(BaseModel):
    companyName: str = Field(min_length=2, max_length=180)
    sector: str = Field(default="", max_length=120)
    industry: str = Field(default="", max_length=120)
    businessSummary: str = Field(default="", max_length=12000)
    products: list[str] = Field(default_factory=list)
    competitors: list[str] = Field(default_factory=list)
    management: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchCompanyProfileDTO(BaseModel):
    symbol: str
    companyName: str
    sector: str
    industry: str
    businessSummary: str
    products: list[str] = Field(default_factory=list)
    competitors: list[str] = Field(default_factory=list)
    management: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    updatedAt: str


class ResearchFundamentalSnapshotRequestDTO(BaseModel):
    periodEnd: str = Field(min_length=8, max_length=20)
    revenue: float | None = None
    pat: float | None = None
    eps: float | None = None
    roe: float | None = None
    roce: float | None = None
    debtToEquity: float | None = None
    operatingMargin: float | None = None
    promoterHolding: float | None = None
    fiiHolding: float | None = None
    diiHolding: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchFundamentalSnapshotDTO(BaseModel):
    periodEnd: str
    revenue: float | None = None
    pat: float | None = None
    eps: float | None = None
    roe: float | None = None
    roce: float | None = None
    debtToEquity: float | None = None
    operatingMargin: float | None = None
    promoterHolding: float | None = None
    fiiHolding: float | None = None
    diiHolding: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResearchFundamentalScoreDTO(BaseModel):
    overall: float
    growth: float
    profitability: float
    balanceSheet: float
    ownershipTrend: float
    coverage: float
    checks: list[dict[str, Any]]


class ResearchFundamentalsResponseDTO(BaseModel):
    symbol: str
    snapshots: list[ResearchFundamentalSnapshotDTO]
    score: ResearchFundamentalScoreDTO
    updatedAt: str | None = None


class ResearchTimelineItemDTO(BaseModel):
    documentId: str
    sourceType: str
    sourceName: str
    title: str
    summary: str
    url: str
    publishedAt: str
    eventLabel: str
    confidence: float
    citations: list[dict[str, Any]] = Field(default_factory=list)


class ResearchTimelineResponseDTO(BaseModel):
    symbol: str
    count: int
    items: list[ResearchTimelineItemDTO]


class ResearchCompanyOverviewResponseDTO(BaseModel):
    symbol: str
    profile: ResearchCompanyProfileDTO | None = None
    fundamentals: ResearchFundamentalScoreDTO | None = None
    documentCoverage: dict[str, Any]
    latestEvents: list[ResearchTimelineItemDTO]


class ResearchAskResponseDTO(BaseModel):
    symbol: str
    query: str
    answer: str
    confidence: float
    citations: list[dict[str, Any]]
    retrieval: dict[str, Any]


class ResearchSourceLinkDTO(BaseModel):
    name: str
    category: str
    url: str
    priority: int
