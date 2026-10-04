from __future__ import annotations

from fastapi import APIRouter, Query

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/live")
def liveness() -> dict:
    return _facade().get_liveness_status()


@router.get("/health/ready")
def readiness() -> dict:
    return _facade().get_readiness_status()


@router.get("/sources")
def sources(refresh: bool = Query(default=False)) -> dict:
    from src.services import market_feed

    state = market_feed.refresh_cache(force=refresh)
    return {
        "sources": state["source_stats"],
        "errors": state["fetch_errors"],
        "fetchedAt": state["fetched_at"],
        "dedupeMode": state["dedupe_mode"],
    }


@router.get("/ai/status")
def ai_status() -> dict:
    """MIA owns no AI runtime: report AIAD (capabilities, local models, GPU) and MIA's call counts."""
    from src.services import ai_gateway

    return {**ai_gateway.status(), "usage": ai_gateway.usage_snapshot(), "last": ai_gateway.last_telemetry()}
