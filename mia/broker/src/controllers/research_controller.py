from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException, Query

from src.dto.research_dto import (
    ResearchAskResponseDTO,
    ResearchCompanyOverviewResponseDTO,
    ResearchCompanyProfileDTO,
    ResearchCompanyProfileUpsertRequestDTO,
    ResearchFundamentalsResponseDTO,
    ResearchFundamentalSnapshotRequestDTO,
    ResearchIngestDocumentRequestDTO,
    ResearchIngestDocumentResponseDTO,
    ResearchSourceLinkDTO,
    ResearchTimelineResponseDTO,
)
from src.services import company_research_service

router = APIRouter()


@router.get("/research/sources/india", response_model=list[ResearchSourceLinkDTO])
def research_sources_india() -> list[ResearchSourceLinkDTO]:
    return [ResearchSourceLinkDTO(**item) for item in company_research_service.list_india_research_sources()]


@router.post("/research/company/{symbol}/profile", response_model=ResearchCompanyProfileDTO)
def research_upsert_company_profile(symbol: str, payload: ResearchCompanyProfileUpsertRequestDTO) -> ResearchCompanyProfileDTO:
    profile = company_research_service.upsert_company_profile(
        symbol=symbol,
        company_name=payload.companyName,
        sector=payload.sector,
        industry=payload.industry,
        business_summary=payload.businessSummary,
        products=payload.products,
        competitors=payload.competitors,
        management=payload.management,
        metadata=payload.metadata,
    )
    return ResearchCompanyProfileDTO(**profile)


@router.post("/research/company/{symbol}/documents", response_model=ResearchIngestDocumentResponseDTO)
def research_ingest_company_document(
    symbol: str,
    payload: ResearchIngestDocumentRequestDTO,
) -> ResearchIngestDocumentResponseDTO:
    try:
        result = company_research_service.ingest_company_document(
            symbol=symbol,
            source_type=payload.sourceType,
            source_name=payload.sourceName,
            source_key=payload.sourceKey,
            title=payload.title,
            body=payload.body,
            url=payload.url,
            published_at=payload.publishedAt,
            metadata=payload.metadata,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Unable to fetch source URL: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ResearchIngestDocumentResponseDTO(**result)


@router.post("/research/company/{symbol}/fundamentals", response_model=ResearchFundamentalsResponseDTO)
def research_upsert_company_fundamentals(
    symbol: str,
    payload: ResearchFundamentalSnapshotRequestDTO,
) -> ResearchFundamentalsResponseDTO:
    try:
        data = company_research_service.upsert_fundamental_snapshot(symbol=symbol, payload=payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ResearchFundamentalsResponseDTO(**data)


@router.get("/research/company/{symbol}/fundamentals", response_model=ResearchFundamentalsResponseDTO)
def research_company_fundamentals(symbol: str) -> ResearchFundamentalsResponseDTO:
    try:
        data = company_research_service.get_company_fundamentals(symbol=symbol)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ResearchFundamentalsResponseDTO(**data)


@router.get("/research/company/{symbol}", response_model=ResearchCompanyOverviewResponseDTO)
def research_company_overview(
    symbol: str,
    limit: int = Query(default=8, ge=1, le=30),
) -> ResearchCompanyOverviewResponseDTO:
    try:
        payload = company_research_service.get_company_overview(symbol=symbol, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ResearchCompanyOverviewResponseDTO(**payload)


@router.get("/research/company/{symbol}/timeline", response_model=ResearchTimelineResponseDTO)
def research_company_timeline(
    symbol: str,
    limit: int = Query(default=25, ge=1, le=100),
    source_type: str = Query(default=""),
) -> ResearchTimelineResponseDTO:
    try:
        payload = company_research_service.get_company_timeline(
            symbol=symbol,
            limit=limit,
            source_type=source_type or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ResearchTimelineResponseDTO(**payload)


@router.get("/research/company/{symbol}/ask", response_model=ResearchAskResponseDTO)
def research_company_ask(
    symbol: str,
    q: str = Query(min_length=2),
    limit: int = Query(default=5, ge=1, le=10),
) -> ResearchAskResponseDTO:
    try:
        payload = company_research_service.ask_company(symbol=symbol, query=q, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ResearchAskResponseDTO(**payload)
