from __future__ import annotations

import asyncio
import json as _json
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
import httpx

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
    sym_list = list(dict.fromkeys(s.strip().upper() for s in (symbols or "").split(",") if s.strip()))
    if not sym_list or len(sym_list) > 50 or any(len(symbol) > 40 or not symbol.replace("-", "").replace("&", "").isalnum() for symbol in sym_list):
        async def invalid_request():
            yield f"data: {_json.dumps({'source': 'none', 'prices': [], 'error': 'invalid_symbols'})}\n\n"
        return StreamingResponse(invalid_request(), media_type="text/event-stream", status_code=400)

    async def event_generator():
        # Resolve the existing cached Kite catalogue once, then lease only the requested tokens
        # from the single Signal Engine KiteTicker. Never fall back to repeated /quote REST calls.
        try:
            from src.services import insight_data_client

            rows = await asyncio.to_thread(insight_data_client.instruments, "NSE")
            wanted = set(sym_list)
            token_symbols = {}
            for row in rows:
                symbol = str(row.get("tradingsymbol") or "").strip().upper()
                token = row.get("instrument_token")
                if symbol in wanted and isinstance(token, int) and not isinstance(token, bool) and token > 0:
                    token_symbols[str(token)] = symbol
            if not token_symbols:
                yield f"data: {_json.dumps({'source': 'none', 'prices': [], 'error': 'symbols_not_in_catalogue'})}\n\n"
                return
            engine = os.getenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005").rstrip("/")
            async with httpx.AsyncClient(timeout=httpx.Timeout(connect=5, read=None, write=5, pool=5)) as client:
                async with client.stream("GET", f"{engine}/ticks/stream", params={"tokens": ",".join(token_symbols)}) as response:
                    if response.status_code != 200:
                        yield f"data: {_json.dumps({'source': 'none', 'prices': [], 'error': 'ticker_stream_unavailable'})}\n\n"
                        return
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        try:
                            packet = _json.loads(line[5:].strip())
                        except (TypeError, ValueError):
                            continue
                        ticks = packet.get("ticks") if isinstance(packet, dict) else None
                        prices = []
                        if isinstance(ticks, dict):
                            for token, tick in ticks.items():
                                symbol = token_symbols.get(str(token))
                                ltp = tick.get("ltp") if isinstance(tick, dict) else None
                                if not symbol or not isinstance(ltp, (int, float)) or isinstance(ltp, bool) or ltp <= 0:
                                    continue
                                prices.append({"symbol": symbol, "exchange": "NSE", "ltp": ltp,
                                               "open": None, "high": None, "low": None, "close": None,
                                               "volume": None, "ohlcFresh": True, "isSnapshot": False,
                                               "priceAt": tick.get("exchange_ts"), "receivedAt": tick.get("recv_ts"),
                                               "ageSeconds": tick.get("age_s")})
                        yield f"data: {_json.dumps({'source': 'KITE_WEBSOCKET', 'fetchedAt': datetime.now(timezone.utc).isoformat(), 'prices': prices, 'ws': packet.get('ws') if isinstance(packet, dict) else None})}\n\n"
        except (httpx.HTTPError, OSError, ValueError, TypeError):
            yield f"data: {_json.dumps({'source': 'none', 'prices': [], 'error': 'ticker_stream_unavailable'})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
