"""
Wealth-enhancement API router — Phases 1–7.

Registers all new endpoints under /wealth prefix.  Every route is
synchronous (FastAPI thread-pool) to be consistent with the existing
codebase pattern (no async service calls needed here).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from src.dto.wealth_dto import (
    FactCheckRequest,
    FactCheckDTO,
    OptimiseRequest,
    OptimiseResponse,
    OptimiseSuggestionDTO,
    RecommendationDTO,
    RecommendationRequest,
    RegimeDTO,
    SentimentSummaryDTO,
    StrategyPerfDTO,
    MacroEventDTO,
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


# ─── Phase 3 – Portfolio Optimisation ────────────────────────────────────────

@router.post("/portfolio/optimise", response_model=OptimiseResponse,
             summary="Run Markowitz portfolio optimisation")
def optimise_portfolio(req: OptimiseRequest):
    from src.services.portfolio_optimizer import suggest_rebalancing

    result = suggest_rebalancing(
        current_holdings = req.holdings,
        account_value    = req.account_value,
        period           = req.period,
        max_weight       = req.max_weight,
    )
    if "error" in result:
        raise HTTPException(status_code=422, detail=result["error"])
    return OptimiseResponse(
        runId          = result.get("runId"),
        symbols        = result["symbols"],
        currentWeights = result["currentWeights"],
        optimalWeights = result["optimalWeights"],
        sharpeBefore   = result["sharpeBefore"],
        sharpeAfter    = result["sharpeAfter"],
        suggestions    = [OptimiseSuggestionDTO(**s) for s in result["suggestions"]],
        generatedAt    = result["generatedAt"],
    )


@router.get("/portfolio/optimise/latest",
            summary="Fetch the most recent optimisation result")
def latest_optimisation():
    from src.services.portfolio_optimizer import get_latest_optimisation
    data = get_latest_optimisation()
    if data is None:
        raise HTTPException(status_code=404,
                            detail="No optimisation has been run yet")
    return data


# ─── Phase 4 – Macro ─────────────────────────────────────────────────────────────────────────────────────────────────────

@router.post("/macro/collect",
             summary="Trigger a fresh macro data collection cycle")
def collect_macro():
    from src.services.macro_collector import collect_macro as _collect
    events = _collect()
    return {"collected": len(events), "events": events}


@router.get("/macro/latest",
            summary="Latest macro indicator values")
def get_macro():
    from src.services.macro_collector import get_latest_macro
    return {"items": get_latest_macro()}


# ─── Phase 5 – Market Regime ─────────────────────────────────────────────────

@router.get("/regime/current", response_model=RegimeDTO,
            summary="Current market regime, read from the ideas service (its one owner); UNAVAILABLE with a reason")
def current_regime():
    # T-957: The server never computes a regime (the old yfinance /regime/classify path is removed).
    from src.services.market_regime import get_current_regime
    return RegimeDTO(**get_current_regime())


# ─── Phase 6 – AI Fact-Check ─────────────────────────────────────────────────

@router.post("/fact-check", response_model=FactCheckDTO,
             summary="Validate numeric claims in an AI-generated summary")
def fact_check(req: FactCheckRequest):
    from src.services.fact_checker import verify
    return FactCheckDTO(**verify(req.symbol, req.ai_text))


# ─── Phase 7 – Strategy performance ──────────────────────────────────────────────────────

@router.get("/signals/performance",
            summary="Strategy win-rate and performance table")
def strategy_performance():
    from src.services.recommendation_service import get_strategy_performance
    rows = get_strategy_performance()
    return {"items": [StrategyPerfDTO(**r) for r in rows]}
