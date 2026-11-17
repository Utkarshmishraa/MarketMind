from __future__ import annotations

import asyncio
import json as _json
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from src.controllers.sse import sse_response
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


CLOSED_HOLD_S = 60.0   # off-market: how often an idle stream re-checks whether prices can move again (keep-alive)


def _quiet_since():
    """The market schedule's quiet spell (the F&O close it began at), None while prices can move (tests replace it)."""
    from src.services import market_state_service

    return market_state_service.quiet_since()


def _closed_snapshot(token_symbols: dict, quiet) -> dict:
    """Off-market: ONE packet of each NSE instrument's last price from the market-data service (its quiet-market
    cache; no ticker lease, no websocket), labelled as the closed session's snapshot. Instruments of other exchanges
    are listed in ``unavailable`` (their price comes with the next session's ticks)."""
    from src.services.market_data import dashboard_market

    nse = {f"NSE:{meta['tradingsymbol']}": meta for meta in token_symbols.values() if meta["exchange"] == "NSE"}
    rows = dashboard_market.quotes(list(nse))["quotes"] if nse else []
    now = datetime.now(timezone.utc)
    prices = []
    for row in rows:
        meta = nse.get(row.get("instrument"))
        ltp = row.get("last_price")
        if not meta or not isinstance(ltp, (int, float)) or ltp <= 0 or row.get("status") not in {"VALID", "STALE"}:
            continue
        stamp = row.get("timestamp")
        age = (now - datetime.fromisoformat(stamp)).total_seconds() if stamp else None
        prices.append({"symbol": meta["symbol"], "exchange": "NSE", "ltp": ltp, "open": row.get("open"), "high": None,
                       "low": None, "close": None, "volume": None, "ohlcFresh": False, "isSnapshot": True,
                       "priceAt": stamp, "receivedAt": None, "ageSeconds": round(age, 1) if age is not None else None,
                       "priceLabel": row.get("price_label")})
    shown = {p["symbol"] for p in prices}
    return {"source": "KITE_SNAPSHOT", "market": "CLOSED", "quietSince": quiet.isoformat(),
            "fetchedAt": now.isoformat(), "prices": prices, "ws": None,
            "unavailable": sorted({m["symbol"] for m in token_symbols.values()} - shown)}


@router.get("/zerodha/prices/stream")
async def live_prices_stream(symbols: str | None = Query(default=None)) -> StreamingResponse:
    sym_list = list(dict.fromkeys(s.strip().upper() for s in (symbols or "").split(",") if s.strip()))
    parsed = []
    for item in sym_list:
        if ":" in item:
            exchange, symbol = item.split(":", 1)
        else:
            symbol = item
            exchange = "NFO" if symbol.endswith(("CE", "PE", "FUT")) else "NSE"
        # T-1314 / T-1308: an index tradingsymbol has single spaces ("NSE:NIFTY 50", "NSE:NIFTY BANK")
        if (exchange not in {"NSE", "NFO", "BSE", "BFO"} or len(symbol) > 40 or "  " in symbol
                or not symbol.replace("-", "").replace("&", "").replace(" ", "").isalnum()):
            parsed = []
            break
        parsed.append((exchange, symbol))
    if not parsed or len(parsed) > 50:
        async def invalid_request():
            yield f"data: {_json.dumps({'source': 'none', 'prices': [], 'error': 'invalid_symbols'})}\n\n"
        return sse_response(invalid_request(), status_code=400)

    async def event_generator():
        # Resolve the existing cached Kite catalogue once, then lease only the requested tokens
        # from the single Signal Engine KiteTicker. Never fall back to repeated /quote REST calls.
        try:
            from src.services import instrument_catalogue   # T-963: the one per-day instrument list

            aliases = {
                "NIFTY": {"NIFTY 50"}, "BANKNIFTY": {"NIFTY BANK"},
                "FINNIFTY": {"NIFTY FIN SERVICE"}, "MIDCPNIFTY": {"NIFTY MID SELECT"},
            }
            token_symbols = {}
            exchanges = {exchange for exchange, _ in parsed}
            catalogues = {exchange: await asyncio.to_thread(instrument_catalogue.instrument_rows, exchange) for exchange in exchanges}
            for exchange, requested_symbol in parsed:
                candidates = aliases.get(requested_symbol, {requested_symbol})
                for row in catalogues[exchange]:
                    symbol = str(row.get("tradingsymbol") or "").strip().upper()
                    token = row.get("instrument_token")
                    if isinstance(token, int) and not isinstance(token, bool):
                        token_id = token
                    elif isinstance(token, str) and token.isdigit():
                        token_id = int(token)
                    else:
                        token_id = 0
                    if symbol in candidates and token_id > 0:
                        token_symbols[str(token_id)] = {"symbol": requested_symbol, "exchange": exchange,
                                                        "tradingsymbol": symbol}
            if not token_symbols:
                yield f"data: {_json.dumps({'source': 'none', 'prices': [], 'error': 'symbols_not_in_catalogue'})}\n\n"
                return
            # Off-market (shared.session.quiet_since): no price can move, so the stream sends one snapshot and holds
            # the connection idle (no Signal Engine lease, no websocket at night) until the next pre-open, then streams.
            quiet = await asyncio.to_thread(_quiet_since)
            if quiet is not None:
                yield f"data: {_json.dumps(await asyncio.to_thread(_closed_snapshot, token_symbols, quiet))}\n\n"
            while quiet is not None:
                await asyncio.sleep(CLOSED_HOLD_S)
                yield ": market closed\n\n"
                quiet = await asyncio.to_thread(_quiet_since)
            engine = os.getenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005").rstrip("/")
            async with httpx.AsyncClient(timeout=httpx.Timeout(connect=5, read=None, write=5, pool=5)) as client:
                # DF-4 / T-808, T-1314: chart and page prices are tier V, the lowest lease: the Desk's contracts (C)
                # and the Tracker's open positions (D) evict them, never the reverse. Universe tokens are pinned.
                # T-2528: the read leases the tokens, so it is a POST with the service token.
                from shared.observability.service_token import service_headers
                async with client.stream("POST", f"{engine}/ticks/stream", headers=service_headers(),
                                         params={"tokens": ",".join(token_symbols), "tier": "V"}) as response:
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
                                resolved = token_symbols.get(str(token))
                                ltp = tick.get("ltp") if isinstance(tick, dict) else None
                                if not resolved or not isinstance(ltp, (int, float)) or isinstance(ltp, bool) or ltp <= 0:
                                    continue
                                prices.append({"symbol": resolved["symbol"], "exchange": resolved["exchange"], "ltp": ltp,
                                               "open": None, "high": None, "low": None, "close": None,
                                               "volume": None, "ohlcFresh": True, "isSnapshot": False,
                                               "priceAt": tick.get("exchange_ts"), "receivedAt": tick.get("recv_ts"),
                                               "ageSeconds": tick.get("age_s")})
                        yield f"data: {_json.dumps({'source': 'KITE_WEBSOCKET', 'fetchedAt': datetime.now(timezone.utc).isoformat(), 'prices': prices, 'ws': packet.get('ws') if isinstance(packet, dict) else None})}\n\n"
        except (httpx.HTTPError, OSError, ValueError, TypeError):
            yield f"data: {_json.dumps({'source': 'none', 'prices': [], 'error': 'ticker_stream_unavailable'})}\n\n"

    return sse_response(event_generator())
