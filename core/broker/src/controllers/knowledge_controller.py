from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from src.dto.news_dto import NewsDetailResponse, NewsListResponse

router = APIRouter()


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

    return get_metrics()  # intake status: ai /v1/operations/jobs (shown on the Batch jobs page)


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


# T-4067: the web front door's owner-read mark (core/web/lib/owner-private.mjs OWNER_READ_HEADER, set by middleware.js for
# the owner and a tester on a proxied read, a browser's own copy always removed): the News read serves the owner-only
# sources' stories (BSE) only on a marked request; no mark, no BSE (fail closed)
OWNER_READ_HEADER = "x-marketmind-owner-read"


def _owner_read(request: Request | None) -> bool:
    return request is not None and request.headers.get(OWNER_READ_HEADER) == "1"


@router.get("/news", response_model=NewsListResponse)
def news(
    region: str = Query(default="IN"),
    large_only: bool = Query(default=True),
    include_us_macro: bool = Query(default=True),
    min_sources: int = Query(default=2),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=18, ge=1),
    window_hours: int = Query(default=72, ge=24, le=720),
    linked_only: bool = Query(default=False),
    about: str = Query(default="", max_length=2000),   # the News card asks once for every symbol you hold or trade
    category: str = Query(default="", max_length=40),   # T-3611 step 8: ai's marks filter the page before it is cut
    severity: str = Query(default="", max_length=10),
    official_only: bool = Query(default=False),
    source: str = Query(default="", max_length=80),
    sector: str = Query(default="", max_length=80),
    request: Request = None,   # FastAPI fills it; a direct call without one is the public read
) -> NewsListResponse:
    from src.services.news_briefing import push_watch_soon

    push_watch_soon()   # T-3109: which stocks' stories to brief ahead (symbols only, in the background, at most every 15 min)
    payload = _facade().list_news(
        region=region,
        large_only=large_only,
        include_us_macro=include_us_macro,
        min_sources=max(1, min(100, min_sources)),
        offset=max(0, offset),
        limit=min(200 if about else 120, max(1, limit)),   # T-3268: the News page's first read is two pages in one
        force=False,
        window_hours=window_hours,
        linked_only=linked_only,
        about=about,
        category=category,
        severity=severity,
        official_only=official_only,
        source=source,
        sector=sector,
        owner=_owner_read(request),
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


@router.get("/news/events/{event_id}")
def news_event(event_id: str, request: Request = None) -> dict:
    """T-3611 step 8: one news event (ai's view): its articles with their roles, corrections apart, published vs
    first-seen, the entities it reaches. Reported information; no personal data; never calls Kite."""
    from src.services import news_reader

    status, body = news_reader.get_event(event_id, owner=_owner_read(request))
    if status != 200:
        raise HTTPException(status_code=404, detail="News event not found")
    return body


@router.get("/news/exposure/{symbol}")
def news_exposure(symbol: str) -> dict:
    """T-3611 step 8: one instrument's modelled exposure links (ai's view, UNCALIBRATED). No personal data."""
    from src.services import news_reader

    status, body = news_reader.get_exposure(symbol.strip().upper())
    if status != 200:
        raise HTTPException(status_code=status if status == 422 else 404, detail="No exposure read for that symbol")
    return body


@router.get("/news/drishti/intelligence")
def news_drishti_intelligence(days: int = Query(default=30, ge=1, le=180)) -> dict:
    """T-4119: the News page's Drishti view (ai's read over stored data and market-data's recorded closes): 0 credits,
    no Kite call. Provider labels are context, not a signal. No personal data."""
    from src.services import news_reader

    status, body = news_reader.get_drishti_intelligence(days)
    if status != 200:
        raise HTTPException(status_code=status if status == 422 else 404, detail="No Drishti view for that window")
    return body


@router.get("/news/event-classes")
def news_event_classes(days: int = Query(default=90, ge=1, le=180), symbol: str = Query(default="", max_length=30)) -> dict:
    """T-3749: the measured past effect of each kind of official filing (ai's view over stored public filings and
    market-data's recorded closes; a name's filings of today with ``symbol``). Context, never a signal. No personal data."""
    from src.services import news_reader

    status, body = news_reader.get_event_classes(days, symbol.strip().upper())
    if status != 200:
        raise HTTPException(status_code=status if status == 422 else 404, detail="No filing-kind view for that request")
    return body


@router.get("/news/{item_id}", response_model=NewsDetailResponse)
def news_item(
    item_id: str,
    refresh: bool = Query(default=False),
    request: Request = None,
) -> NewsDetailResponse:
    item = _facade().get_news_item(item_id=item_id, force=refresh, owner=_owner_read(request))
    if not item:
        raise HTTPException(status_code=404, detail="News item not found")
    return NewsDetailResponse(**item)


@router.get("/news/{item_id}/briefing")
def news_item_briefing(item_id: str, request: Request = None) -> dict:
    """T-3109: the story drawer's briefing (checked AI summary, earlier related stories, price reaction from recorded
    data). Answers at once, "No briefing yet" included; holds no personal data; never calls Kite."""
    from src.services import news_briefing

    return news_briefing.get_briefing(item_id, owner=_owner_read(request))   # T-4234: an owner-only story's briefing is the owner's
