from __future__ import annotations

import asyncio
from copy import deepcopy
import json as _json

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import StreamingResponse

from src.dto.ticker_dto import (
    TickerAlertsResponseDTO,
    TickerScanStatusDTO,
    TickerScanTriggerResponseDTO,
    TickerUniverseSyncResponseDTO,
    TickerUniverseResponseDTO,
    TickerWatchlistMutationResponseDTO,
    TickerWatchlistResponseDTO,
)
from src.services.technical_decision_service import build_position_sizing

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/tickers/universe", response_model=TickerUniverseResponseDTO)
def tickers_universe(
    query: str = Query(default=""),
    signal: str = Query(default=""),
    exchange: str = Query(default=""),
    relevant_only: bool = Query(default=True),
    offset: int = Query(default=0),
    limit: int = Query(default=200),
    tradability_class: str = Query(default=""),
) -> TickerUniverseResponseDTO:
    payload = _facade().list_ticker_universe(
        query=query,
        signal=signal,
        exchange=exchange,
        relevant_only=relevant_only,
        offset=max(0, offset),
        limit=min(500, max(1, limit)),
        tradability_class=tradability_class,
    )
    return TickerUniverseResponseDTO(**payload)


@router.get("/tickers/alerts", response_model=TickerAlertsResponseDTO)
def tickers_alerts(limit: int = Query(default=50)) -> TickerAlertsResponseDTO:
    payload = _facade().list_ticker_alerts(limit=min(200, max(1, limit)))
    return TickerAlertsResponseDTO(**payload)


@router.get("/tickers/scan/status", response_model=TickerScanStatusDTO)
def tickers_scan_status() -> TickerScanStatusDTO:
    payload = _facade().get_ticker_scan_status()
    return TickerScanStatusDTO(**payload)


@router.post("/tickers/scan/run", response_model=TickerScanTriggerResponseDTO)
def tickers_scan_run(
    force_universe_refresh: bool = Query(default=False),
    max_symbols: int = Query(default=0),
) -> TickerScanTriggerResponseDTO:
    payload = _facade().trigger_ticker_scan(
        force_universe_refresh=force_universe_refresh,
        max_symbols=max_symbols if max_symbols > 0 else None,
    )
    return TickerScanTriggerResponseDTO(**payload)


@router.post("/tickers/universe/sync", response_model=TickerUniverseSyncResponseDTO)
async def tickers_universe_sync(
    force_refresh: bool = Query(default=True),
) -> TickerUniverseSyncResponseDTO:
    import asyncio as _asyncio, functools as _functools
    loop = _asyncio.get_event_loop()
    payload = await loop.run_in_executor(
        None,
        _functools.partial(_facade().sync_ticker_universe, force_refresh=force_refresh),
    )
    return TickerUniverseSyncResponseDTO(**payload)


@router.post("/tickers/maintenance/reset-history")
def tickers_reset_history(
    clear_rag_snapshots: bool = Query(default=True),
    restart_scan: bool = Query(default=True),
) -> dict:
    facade = _facade()
    payload = facade.reset_ticker_history(clear_rag_snapshots=clear_rag_snapshots)
    if restart_scan:
        payload["scanTrigger"] = facade.trigger_ticker_scan(force_universe_refresh=False, max_symbols=None)
    return payload


@router.get("/tickers/watchlist", response_model=TickerWatchlistResponseDTO)
def tickers_watchlist() -> TickerWatchlistResponseDTO:
    payload = _facade().list_ticker_watchlist()
    return TickerWatchlistResponseDTO(**payload)


@router.post("/tickers/watchlist", response_model=TickerWatchlistMutationResponseDTO)
def tickers_watchlist_add(payload: dict | None = Body(default=None)) -> TickerWatchlistMutationResponseDTO:
    body = payload or {}
    symbol = str(body.get("symbol") or "").strip().upper()
    source = str(body.get("source") or "manual").strip().lower() or "manual"
    result = _facade().add_ticker_watchlist(symbol=symbol, source=source)
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return TickerWatchlistMutationResponseDTO(**result)


@router.delete("/tickers/watchlist/{symbol}", response_model=TickerWatchlistMutationResponseDTO)
def tickers_watchlist_remove(symbol: str) -> TickerWatchlistMutationResponseDTO:
    result = _facade().remove_ticker_watchlist(symbol=symbol)
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return TickerWatchlistMutationResponseDTO(**result)


@router.get("/tickers/crossovers")
def tickers_crossovers(
    limit: int = Query(default=200),
    hours: int = Query(default=72),
) -> dict:
    return _facade().list_crossover_alerts(limit=min(500, max(1, limit)), hours=max(1, hours))


@router.get("/tickers/opportunities")
def tickers_opportunities(
    account_value: float = Query(default=200000.0, gt=0),
    max_positions: int = Query(default=4, ge=1, le=20),
    min_confidence: float = Query(default=60.0, ge=0, le=100),
    exchange: str = Query(default=""),
) -> dict:
    return _facade().list_ticker_opportunities(
        account_value=account_value,
        max_positions=max_positions,
        min_confidence=min_confidence,
        exchange=exchange,
    )


@router.get("/tickers/alerts/stream")
async def tickers_alerts_stream(since_id: int = Query(default=0)) -> StreamingResponse:
    async def event_generator():
        last_id = since_id
        yield f"data: {_json.dumps({'connected': True, 'sinceId': last_id})}\n\n"
        while True:
            new_alerts = _facade().get_sse_alerts_since(last_id)
            for alert in new_alerts:
                last_id = max(last_id, int(alert.get("id", 0)))
                yield f"data: {_json.dumps(alert)}\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/tickers/{symbol}/analysis")
def tickers_symbol_analysis(
    symbol: str,
    exchange: str = Query(default=""),
    account_value: float | None = Query(default=None, gt=0, le=1_000_000_000),
    risk_percent: float | None = Query(default=None, gt=0, le=10),
    force: bool = Query(default=False, description="Force a fresh computation, bypassing the snapshot cache"),
) -> dict:
    # FT-35: a malformed request is rejected before the (slow) provider lookups.
    if (account_value is None) != (risk_percent is None):
        raise HTTPException(
            status_code=422,
            detail="account_value and risk_percent must be provided together.",
        )
    result = _facade().scan_single_ticker(symbol.upper(), exchange_hint=exchange, force=force)
    if result.get("error") == "insufficient_data":
        detail = f"No market data for {symbol} on supported providers. Try the other exchange listing."
        raise HTTPException(status_code=404, detail=detail)
    if account_value is not None and risk_percent is not None and result.get("decisionEnvelope"):
        result = deepcopy(result)
        result["decisionEnvelope"]["positionSizing"] = build_position_sizing(
            result["decisionEnvelope"],
            account_value,
            risk_percent,
        )
    return result
