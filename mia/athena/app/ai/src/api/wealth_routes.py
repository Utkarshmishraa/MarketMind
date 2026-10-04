"""
Wealth-enhancement API router — Phases 1–7.

Registers all new endpoints under /wealth prefix.  Every route is
synchronous (FastAPI thread-pool) to be consistent with the existing
codebase pattern (no async service calls needed here).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from src.dto.wealth_dto import (
    BacktestRequest,
    BacktestResponse,
    BacktestMetrics,
    BacktestTradeDTO,
    CalibrationRequest,
    CalibrationResponse,
    RuntimeParameterHistoryDTO,
    RuntimeParameterProfileDTO,
    RuntimeParameterRestoreResponseDTO,
    FeedbackRequest,
    FeedbackResponse,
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


# ─── Phase 1 – Backtest ──────────────────────────────────────────────────────

@router.post("/backtest/run", response_model=BacktestResponse,
             summary="Run a historical backtest for a symbol")
def run_backtest(req: BacktestRequest):
    from src.services.backtest_service import run_backtest as _run, save_backtest
    result = _run(req.symbol.upper(), req.start_date, req.end_date, req.config)
    if result is None:
        raise HTTPException(status_code=404,
                            detail=f"No price data found for {req.symbol}")
    run_id = save_backtest(req.symbol.upper(), req.start_date, req.end_date,
                           req.config, result)
    metrics = BacktestMetrics(**result["metrics"])
    trades  = [BacktestTradeDTO(**t) for t in result["trades"]]
    return BacktestResponse(run_id=run_id, symbol=req.symbol.upper(),
                            metrics=metrics, trades=trades)


@router.get("/backtest/runs",
            summary="List recent backtest run summaries")
def list_backtest_runs(
    symbol: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
):
    from src.services.backtest_service import list_backtest_runs as _list
    return {"runs": _list(symbol, limit)}


@router.get("/backtest/runs/{run_id}",
            summary="Get full backtest run with trades")
def get_backtest_run(run_id: int):
    from src.services.backtest_service import get_backtest_run as _get
    data = _get(run_id)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Backtest run {run_id} not found")
    return data


@router.post("/backtest/calibrate", response_model=CalibrationResponse,
             summary="Calibrate runtime signal and gate thresholds from backtests")
def calibrate_backtest(req: CalibrationRequest):
    from src.services.signal_calibration_service import calibrate_runtime_params
    result = calibrate_runtime_params(
        req.symbol.upper(),
        req.start_date,
        req.end_date,
        req.config,
        profile=req.profile,
        regime=req.regime,
        activate=req.activate,
    )
    if "error" in result:
        raise HTTPException(status_code=422, detail=result["error"])
    return CalibrationResponse(**result)


@router.get("/backtest/calibration/current", response_model=RuntimeParameterProfileDTO,
            summary="Get the current persisted runtime signal parameter profile")
def get_current_calibration_profile(regime: str | None = Query(default=None)):
    from src.services.signal_calibration_service import get_runtime_param_profile
    return RuntimeParameterProfileDTO(**get_runtime_param_profile(regime=regime))


@router.get("/backtest/calibration/profiles",
            summary="List persisted runtime calibration profiles")
def list_calibration_profiles():
    from src.services.signal_calibration_service import list_runtime_profiles
    items = [RuntimeParameterProfileDTO(**item) for item in list_runtime_profiles()]
    return {"items": items, "count": len(items)}


@router.post("/backtest/calibration/profiles/{profile}/activate", response_model=RuntimeParameterProfileDTO,
             summary="Activate a persisted runtime calibration profile")
def activate_calibration_profile(profile: str):
    from src.services.signal_calibration_service import activate_runtime_profile
    result = activate_runtime_profile(profile)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return RuntimeParameterProfileDTO(**result)


@router.get("/backtest/calibration/history",
            summary="List recent calibration parameter snapshots")
def list_calibration_history(limit: int = Query(default=10, ge=1, le=100)):
    from src.services.signal_calibration_service import list_runtime_param_history
    items = [RuntimeParameterHistoryDTO(**item) for item in list_runtime_param_history(limit=limit)]
    return {"items": items, "count": len(items)}


@router.post("/backtest/calibration/history/{history_id}/restore", response_model=RuntimeParameterRestoreResponseDTO,
             summary="Restore the current runtime signal parameters from a saved history item")
def restore_calibration_history_item(history_id: int):
    from src.services.signal_calibration_service import restore_runtime_params_from_history
    result = restore_runtime_params_from_history(history_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return RuntimeParameterRestoreResponseDTO(**result)


# ─── Phase 2 – Recommendations ───────────────────────────────────────────────

@router.post("/recommendations/single", response_model=RecommendationDTO,
             summary="Generate a trade recommendation for one signal")
def single_recommendation(req: RecommendationRequest):
    from src.services.recommendation_service import generate_recommendation
    rec = generate_recommendation(
        symbol        = req.symbol.upper(),
        signal        = req.signal.upper(),
        confidence    = req.confidence,
        account_value = req.account_value,
    )
    if "error" in rec:
        raise HTTPException(status_code=404, detail=rec["error"])
    return RecommendationDTO(**rec)


@router.get("/recommendations",
            summary="Recommendations for recent high-quality alerts")
def list_recommendations(
    account_value: float = Query(default=100_000.0, gt=0),
    hours: int = Query(default=24, ge=1, le=168),
    limit: int = Query(default=20, ge=1, le=50),
):
    from src.services.recommendation_service import recommendations_for_recent_alerts
    recs = recommendations_for_recent_alerts(account_value=account_value,
                                              hours=hours, limit=limit)
    return {"items": recs, "count": len(recs)}


@router.get("/recommendations/{symbol}", response_model=RecommendationDTO,
            summary="Recommendation for the latest active alert on a symbol")
def recommendation_for_symbol(
    symbol: str,
    account_value: float = Query(default=100_000.0, gt=0),
):
    from src.services.recommendation_service import generate_recommendation
    from src.services.wealth_db import connect_db, ensure_wealth_schema
    import sqlite3

    ensure_wealth_schema()
    try:
        with connect_db() as conn:
            row = conn.execute(
                """
                SELECT signal, confidence FROM ticker_alerts
                WHERE symbol = ? AND severity IN ('critical','high','medium')
                ORDER BY created_at DESC LIMIT 1
                """,
                (symbol.upper(),),
            ).fetchone()
    except Exception:
        row = None

    if not row:
        raise HTTPException(status_code=404,
                            detail=f"No recent active alert for {symbol}")
    sig, conf = row
    rec = generate_recommendation(symbol.upper(), sig, float(conf), account_value)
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


# ─── Phase 4 – Macro & Sentiment ─────────────────────────────────────────────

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


@router.post("/sentiment/analyse",
             summary="Run VADER sentiment on recent headlines")
def analyse_sentiment(hours: int = Query(default=24, ge=1, le=168)):
    from src.services.sentiment_collector import analyse_recent_headlines
    return analyse_recent_headlines(hours=hours)


@router.get("/sentiment/latest",
            summary="Most recent sentiment events")
def get_sentiment(limit: int = Query(default=20, ge=1, le=100)):
    from src.services.sentiment_collector import get_latest_sentiment
    return {"items": get_latest_sentiment(limit=limit)}


# ─── Phase 5 – Market Regime ─────────────────────────────────────────────────

@router.post("/regime/classify", response_model=RegimeDTO,
             summary="Run a fresh Nifty-based market regime classification")
def classify_regime():
    from src.services.market_regime import classify_regime as _classify
    result = _classify()
    if result.get("error"):
        raise HTTPException(status_code=503, detail=result["error"])
    return RegimeDTO(
        regime     = result["regime"],
        adx        = result["adx"],
        atrPct     = result["atr_pct"],
        niftyClose = result["nifty_close"],
        capturedAt = result["classifiedAt"],
        decayRate  = 0.01,
    )


@router.get("/regime/current", response_model=RegimeDTO,
            summary="Latest market regime from DB (or fresh classify if none)")
def current_regime():
    from src.services.market_regime import get_current_regime
    data = get_current_regime()
    return RegimeDTO(**data)


# ─── Phase 6 – AI Fact-Check ─────────────────────────────────────────────────

@router.post("/fact-check", response_model=FactCheckDTO,
             summary="Validate numeric claims in an AI-generated summary")
def fact_check(req: FactCheckRequest):
    from src.services.fact_checker import verify
    return FactCheckDTO(**verify(req.symbol, req.ai_text))


# ─── Phase 7 – Feedback ──────────────────────────────────────────────────────

@router.post("/signals/feedback", response_model=FeedbackResponse,
             summary="Record user action and optional outcome for a signal")
def give_feedback(req: FeedbackRequest):
    from src.services.signal_feedback_service import record_feedback
    result = record_feedback(
        signal_id    = req.signal_id,
        action_taken = req.action_taken,
        outcome_pct  = req.outcome_pct,
        notes        = req.notes,
    )
    if "error" in result:
        raise HTTPException(status_code=422, detail=result["error"])
    return FeedbackResponse(**result)


@router.get("/signals/feedback",
            summary="Feedback history, optionally filtered by symbol or signal type")
def feedback_history(
    symbol:      str | None = Query(default=None),
    signal_type: str | None = Query(default=None),
    limit:       int = Query(default=50, ge=1, le=200),
):
    from src.services.signal_feedback_service import get_feedback_history
    return {"items": get_feedback_history(symbol, signal_type, limit)}


@router.get("/signals/performance",
            summary="Strategy win-rate and performance table")
def strategy_performance():
    from src.services.signal_feedback_service import get_strategy_performance
    rows = get_strategy_performance()
    return {"items": [StrategyPerfDTO(**r) for r in rows]}
