"""
Wealth API router: the one-signal recommendation and the current regime read, under /wealth.  Every route is
synchronous (FastAPI thread-pool) to be consistent with the existing
codebase pattern (no async service calls needed here).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from src.dto.wealth_dto import (
    RecommendationDTO,
    RecommendationRequest,
    RegimeDTO,
)

router = APIRouter(prefix="/wealth", tags=["wealth"])


# ─── Phase 2 – Recommendations ───────────────────────────────────────────────

@router.post("/recommendations/single", response_model=RecommendationDTO,
             summary="Generate a trade recommendation for one signal")
def single_recommendation(req: RecommendationRequest):
    from src.services.recommendation_service import generate_recommendation
    rec = generate_recommendation(
        symbol        = req.symbol.upper(),
        signal        = req.signal.upper(),
        confidence    = req.confidence,
    )
    if "error" in rec:
        raise HTTPException(status_code=404, detail=rec["error"])
    return RecommendationDTO(**rec)


# ─── Phase 5 – Market Regime ─────────────────────────────────────────────────

@router.get("/regime/current", response_model=RegimeDTO,
            summary="Current market regime, read from the ideas service (its one owner); UNAVAILABLE with a reason")
def current_regime():
    # T-957: The server never computes a regime (the old yfinance /regime/classify path is removed).
    from src.services.market_regime import get_current_regime
    return RegimeDTO(**get_current_regime())
