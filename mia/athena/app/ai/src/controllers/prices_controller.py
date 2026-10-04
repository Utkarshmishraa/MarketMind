from __future__ import annotations

import asyncio
import json as _json

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/zerodha/live-prices")
def live_prices(symbols: str | None = Query(default=None)) -> dict:
    sym_list = [s.strip().upper() for s in symbols.split(",")] if symbols else None
    return _facade().get_live_prices(sym_list)


@router.post("/zerodha/live-prices/refresh-snapshot")
def live_prices_refresh_snapshot() -> dict:
    return _facade().refresh_snapshot_ltp()


@router.get("/zerodha/market-state")
def zerodha_market_state() -> dict:
    from src.services.market_state_service import resolve_data_mode  # never exported by the news facade

    return resolve_data_mode()


@router.get("/zerodha/prices/stream")
async def live_prices_stream(symbols: str | None = Query(default=None)) -> StreamingResponse:
    sym_list = [s.strip().upper() for s in symbols.split(",")] if symbols else None

    async def event_generator():
        try:
            payload = _facade().get_live_prices(sym_list)
            yield f"data: {_json.dumps(payload)}\n\n"
        except Exception as exc:
            yield f"data: {_json.dumps({'error': str(exc)})}\n\n"

        while True:
            await asyncio.sleep(15)
            try:
                payload = _facade().get_live_prices(sym_list)
                yield f"data: {_json.dumps(payload)}\n\n"
            except Exception as exc:
                yield f"data: {_json.dumps({'error': str(exc)})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
