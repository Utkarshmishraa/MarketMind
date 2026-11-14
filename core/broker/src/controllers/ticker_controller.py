from __future__ import annotations

from fastapi import APIRouter, Query

from src.dto.ticker_dto import (
    TickerScanStatusDTO,
    TickerScanTriggerResponseDTO,
    TickerUniverseSyncResponseDTO,
    TickerUniverseResponseDTO,
)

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
