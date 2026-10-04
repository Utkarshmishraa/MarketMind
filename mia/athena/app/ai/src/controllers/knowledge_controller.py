from __future__ import annotations

import threading
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from src.dto.news_consolidated_dto import ConsolidatedNewsCardDTO, StockDeepDiveDTO
from src.dto.news_dto import DedupeRequest, DedupeResponse, NewsDetailResponse, NewsListResponse
from src.services.market_feed import start_news_refresh

router = APIRouter()
_knowledge_sync_lock = threading.Lock()
_knowledge_sync_state: dict = {
    "running": False,
    "startedAt": None,
    "finishedAt": None,
    "lastStatus": "idle",
    "lastResult": None,
}


def _facade():
    from src.controllers import news_controller

    return news_controller


class ResearchQuestion(BaseModel):
    query: str = Field(min_length=1,max_length=4000)
    symbol: str | None = Field(default=None,max_length=40)
    source_type: str | None = Field(default=None,max_length=80)
    as_of: str | None = Field(default=None,max_length=60)


@router.post('/knowledge/ask')
def grounded_question(question: ResearchQuestion):
    from src.services.grounded_research import ask
    try:
        return ask(question.query,question.symbol,question.source_type,question.as_of)
    except ValueError as error:
        raise HTTPException(422,str(error)) from error


@router.get("/knowledge/metrics")
def knowledge_metrics() -> dict:
    from src.services.knowledge_client import get_metrics

    return get_metrics()  # intake status: AIAD /v1/operations/jobs (shown on the Batch jobs page)


@router.get("/knowledge/search")
def knowledge_search(
    q: str = Query(default=""),
    symbol: str = Query(default=""),
    source_type: str = Query(default=""),
    limit: int = Query(default=5, ge=1, le=25),
    as_of: str | None = Query(default=None),
) -> dict:
    from src.services.knowledge_client import search_knowledge

    try:
        return search_knowledge(q, symbol=symbol or None, source_type=source_type or None, limit=limit, as_of=as_of)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/knowledge/documents")
def knowledge_documents(
    symbol: str = Query(default=""),
    source_type: str = Query(default=""),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    from src.services.knowledge_client import list_documents

    return list_documents(limit=limit, symbol=symbol or None, source_type=source_type or None)


@router.post("/knowledge/sync")
def knowledge_sync() -> dict:
    """Kick off RAG bootstrap + ticker snapshot indexing in the background."""
    from src.services.knowledge_client import sync_knowledge

    if not _knowledge_sync_lock.acquire(blocking=False):
        return {
            "status": "running",
            "accepted": True,
            "startedAt": _knowledge_sync_state.get("startedAt"),
            "lastStatus": _knowledge_sync_state.get("lastStatus"),
            "lastResult": _knowledge_sync_state.get("lastResult"),
        }

    _knowledge_sync_state["running"] = True
    _knowledge_sync_state["startedAt"] = datetime.now(timezone.utc).isoformat()
    _knowledge_sync_state["lastStatus"] = "running"
    _knowledge_sync_state["lastResult"] = None

    def _job() -> None:
        try:
            result = sync_knowledge(snapshot_limit=120)
            if result.get("status") == "locked":
                _knowledge_sync_state["lastStatus"] = "locked"
            else:
                _knowledge_sync_state["lastStatus"] = "ok"
            _knowledge_sync_state["lastResult"] = result
        except Exception as exc:
            _knowledge_sync_state["lastStatus"] = "error"
            _knowledge_sync_state["lastResult"] = {"status": "error", "detail": str(exc)}
        finally:
            _knowledge_sync_state["running"] = False
            _knowledge_sync_state["finishedAt"] = datetime.now(timezone.utc).isoformat()
            _knowledge_sync_lock.release()

    threading.Thread(target=_job, daemon=True, name="knowledge-sync-job").start()
    return {
        "status": "accepted",
        "accepted": True,
        "running": True,
        "startedAt": _knowledge_sync_state.get("startedAt"),
        "message": "Knowledge sync started in background.",
    }


@router.get("/knowledge/sync/status")
def knowledge_sync_status() -> dict:
    """Progress of the background publish started by POST /knowledge/sync (the POST returns before counts exist)."""
    result = _knowledge_sync_state.get("lastResult") or {}
    return {"running": bool(_knowledge_sync_state.get("running")), "status": _knowledge_sync_state.get("lastStatus"),
            "startedAt": _knowledge_sync_state.get("startedAt"), "finishedAt": _knowledge_sync_state.get("finishedAt"),
            "published": result.get("published"), "rejected": result.get("rejected"),
            "snapshotDocumentsIndexed": result.get("snapshotDocumentsIndexed"),
            "detail": result.get("detail") or result.get("error")}


@router.get("/news", response_model=NewsListResponse)
def news(
    refresh: bool = Query(default=False),
    region: str = Query(default="IN"),
    large_only: bool = Query(default=True),
    include_us_macro: bool = Query(default=True),
    ai_model: str = Query(default="maximum_accuracy"),
    min_sources: int = Query(default=2),
    offset: int = Query(default=0),
    limit: int = Query(default=18),
    window_hours: int = Query(default=72, ge=24, le=720),
) -> NewsListResponse:
    if refresh:
        start_news_refresh()
    payload = _facade().list_news(
        region=region,
        large_only=large_only,
        include_us_macro=include_us_macro,
        min_sources=max(1, min(100, min_sources)),
        offset=max(0, offset),
        limit=min(60, max(1, limit)),
        force=False,
        window_hours=window_hours,
    )
    return _valid_news_payload(payload)


def _valid_news_payload(payload: dict) -> dict:
    """T-175 (RTX: /news returned 500): validate each story on its own. A story that does not fit the response
    model is skipped and logged with the exact field errors instead of failing the whole page; the page header
    reports how many were skipped. Missing top-level blocks get neutral, clearly empty defaults."""
    import logging

    from pydantic import ValidationError

    from src.dto.news_dto import NewsItem

    log = logging.getLogger(__name__)
    payload = dict(payload or {})
    kept, skipped = [], []
    for item in payload.get("items") or []:
        try:
            kept.append(NewsItem.model_validate(item).model_dump())
        except ValidationError as exc:
            errors = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])
            skipped.append((item or {}).get("id", "?"))
            log.warning("news story %s skipped: %s", (item or {}).get("id", "?"), errors)
    payload["items"] = kept
    payload.setdefault("total", len(kept))
    payload.setdefault("page", {"offset": 0, "limit": len(kept), "returned": len(kept), "hasMore": False, "nextOffset": None})
    payload.setdefault("marketMood", {"bias": "UNKNOWN", "topFactors": []})
    payload.setdefault("fetchedAt", None)
    if skipped:
        payload["skippedInvalid"] = len(skipped)
    try:
        NewsListResponse.model_validate(payload)
    except ValidationError as exc:
        log.error("news list response invalid: %s", "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:8]))
        raise HTTPException(500, "News list is malformed: " + "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:3])) from exc
    return payload


@router.get("/news/consolidated", response_model=list[ConsolidatedNewsCardDTO])
def news_consolidated(
    region: str = Query(default="IN"),
    large_only: bool = Query(default=True),
    include_us_macro: bool = Query(default=True),
    ai_model: str = Query(default="maximum_accuracy"),
    min_sources: int = Query(default=2),
) -> list[ConsolidatedNewsCardDTO]:
    cards = _facade().NewsConsolidationService.consolidated_cards(
        region=region,
        large_only=large_only,
        include_us_macro=include_us_macro,
        min_sources=min_sources,
        ai_model=ai_model,
    )
    return [ConsolidatedNewsCardDTO(**card) for card in cards]


@router.get("/stocks/{ticker}/deep-dive", response_model=StockDeepDiveDTO)
def stock_deep_dive(
    ticker: str,
    ai_model: str = Query(default="maximum_accuracy"),
) -> StockDeepDiveDTO:
    try:
        payload = _facade().NewsConsolidationService.stock_deep_dive(ticker=ticker, ai_model=ai_model)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return StockDeepDiveDTO(**payload)


@router.get("/news/{item_id}", response_model=NewsDetailResponse)
def news_item(
    item_id: str,
    refresh: bool = Query(default=False),
    ai_model: str = Query(default="maximum_accuracy"),
) -> NewsDetailResponse:
    item = _facade().get_news_item(item_id=item_id, ai_model=ai_model, force=refresh)
    if not item:
        raise HTTPException(status_code=404, detail="News item not found")
    return NewsDetailResponse(**item)


@router.post("/dedupe", response_model=DedupeResponse)
def dedupe(payload: DedupeRequest) -> DedupeResponse:
    return _facade().dedupe_stories(payload)
