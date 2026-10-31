"""T-2509 / T-2518: the margin one lot of a contract needs, from Kite's order-margin CALCULATION, served by the one
Kite caller (market-data). Calculation only: no order is placed, modified or cancelled, and nothing on the account
changes.

Owner decision 31 Oct 2026 (T-2509): "ALLOW Kite's margin calculation in the read-only allowlist". The one approved Kite
calculation (KITE_CALCULATION below, with its primary source): ``POST /margins/orders``, Kite Connect v3 "Margin
calculation" (https://kite.trade/docs/connect/v3/margins/, retrieved 2026-10-31): "Calculates margins for each order
considering the existing positions and open orders"; the body is a JSON list of order-shaped objects (exchange,
tradingsymbol, transaction_type, variety, product, order_type, quantity, price, trigger_price); the answer per order
carries span, exposure, option_premium, additional, ... and ``total``. It is POST only because Kite takes the list as a
JSON body; it is a calculation like GET /user/margins, never an order. The guard tests/ops/test_t2498_no_order_path.py
allows exactly this path in exactly this file and nothing else.

T-2518 (31 Oct 2026): moved from the broker service (its T-1520 gateway exception) to market-data, which owns every
other Kite read (docs/architecture/owners.yaml kite_gateway). The call goes through market-data's Kite client
(``KiteClient._send``: the session file the server writes, the rejected-token memory, the endpoint-class queue and the
shared kite_limiter budget, family ``other``); a development PC has no session (KITE_NOT_CONFIGURED, it never logs in,
CLAUDE.md). Fixed outcome codes (no Kite body or exception text reaches the answer or the log) and a short in-process
cache per (contract, side, quantity, product, price) so a Desk refresh does not ask Kite again (a load control, not a
market number). Only four numbers are kept: total, span, exposure, option_premium.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import datetime

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from market_data.kite import IST, KiteError
from shared.contracts.kite_session import kite_login_headers

log = logging.getLogger(__name__)

# The ONE Kite write-method call MarketMind makes, and it is a calculation (owner 31 Oct 2026). Primary source:
KITE_CALCULATION = {
    "method": "POST", "path": "/margins/orders",
    "source": {"url": "https://kite.trade/docs/connect/v3/margins/",
               "title": "Margin calculation - Kite Connect 3 / API documentation", "retrieved": "2026-10-31"},
    "decision": "owner 31 Oct 2026 (T-2509): allowed in the read-only allowlist; calculation only, no order"}
ROUTE = "/api/kite/order-margin"
SOURCE = "KITE_ORDER_MARGINS"
FIELDS = ("total", "span", "exposure", "option_premium")
CACHE_SECONDS = 30.0
CACHE_MAX = 256
EXCHANGES = frozenset({"NSE", "BSE", "NFO", "BFO", "MCX", "CDS", "BCD"})
SIDES = frozenset({"BUY", "SELL"})
PRODUCTS = frozenset({"CNC", "NRML", "MIS"})

OK = "OK"
SESSION_INVALID = "SESSION_INVALID"
UNAVAILABLE = "KITE_ORDER_MARGIN_UNAVAILABLE"
UNCONFIGURED = "KITE_NOT_CONFIGURED"
# market-data's Kite client status -> the fixed answer code (any other status: UNAVAILABLE)
_CODES = {"UNCONFIGURED": UNCONFIGURED, "TOKEN_EXPIRED": SESSION_INVALID}


class OrderMarginError(Exception):
    """Carries one fixed outcome code (never upstream text)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _finite(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def order_of(exchange: str, tradingsymbol: str, side: str, quantity: int, product: str, price: float | None) -> dict:
    """The one order-shaped object Kite's calculation takes (a LIMIT at ``price`` when given, else MARKET). Raises
    ValueError on anything outside the documented values (the route answers 422)."""
    exchange, side, product = str(exchange).upper(), str(side).upper(), str(product).upper()
    symbol = str(tradingsymbol or "").strip().upper()
    if exchange not in EXCHANGES or side not in SIDES or product not in PRODUCTS:
        raise ValueError("exchange, side or product is not a Kite value")
    if not symbol or len(symbol) > 64 or not all(c.isalnum() or c in "-&_" for c in symbol):
        raise ValueError("tradingsymbol is not a Kite trading symbol")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("quantity must be a positive whole number")
    limit = _finite(price)
    if limit is not None and limit <= 0:
        raise ValueError("price must be positive")
    return {"exchange": exchange, "tradingsymbol": symbol, "transaction_type": side, "variety": "regular",
            "product": product, "order_type": "LIMIT" if limit is not None else "MARKET", "quantity": quantity,
            "price": limit or 0, "trigger_price": 0}


def normalise(data) -> dict:
    """Kite's answer (a list with one row per order) -> the four kept numbers. ``total`` must be a finite number."""
    row = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else None
    if row is None or _finite(row.get("total")) is None:
        raise OrderMarginError(UNAVAILABLE)
    out = {name: _finite(row.get(name)) for name in FIELDS}
    out["fetched_at"] = datetime.now(IST).isoformat()
    out["source"] = SOURCE
    out["basis"] = "Kite margin calculation, considering the account's existing positions and open orders"
    return out


async def _calculate(kite, order: dict) -> dict:
    """One call of the approved calculation through market-data's Kite client (session, queue, shared limiter)."""
    path = KITE_CALCULATION["path"]

    async def send(client, url, headers):
        return await client.post(url, json=[order], headers=headers)
    try:
        data = kite._answer(*await kite._send(path, send=send))
    except KiteError as error:
        raise OrderMarginError(_CODES.get(error.status, UNAVAILABLE)) from None
    return normalise(data)


_cache: dict[tuple, dict] = {}   # key -> {"at": monotonic seconds, "value": dict} or {"at": ..., "error": code}


def clear_cache() -> None:
    _cache.clear()


async def order_margin(kite, order: dict, now=time.monotonic) -> dict:
    """The kept numbers for one order. Raises OrderMarginError(code). At most one Kite call per order shape per
    CACHE_SECONDS (errors included)."""
    key = tuple(order[k] for k in ("exchange", "tradingsymbol", "transaction_type", "product", "quantity", "price"))
    hit = _cache.get(key)
    if hit and now() - hit["at"] < CACHE_SECONDS:
        if "error" in hit:
            raise OrderMarginError(hit["error"])
        return dict(hit["value"])
    try:
        value = await _calculate(kite, order)
    except OrderMarginError as error:
        _cache[key] = {"at": now(), "error": error.code}
        log.warning("kite_order_margin status=%s", error.code)
        raise
    _cache[key] = {"at": now(), "value": value}
    if len(_cache) > CACHE_MAX:   # bounded: drop what has expired (a Desk asks for a handful of contracts)
        for old in [k for k, v in _cache.items() if now() - v["at"] >= CACHE_SECONDS]:
            del _cache[old]
    log.info("kite_order_margin status=%s", OK)
    return dict(value)


def install(app: FastAPI, data) -> None:
    @app.get(ROUTE)
    async def kite_order_margin(exchange: str = Query(min_length=2, max_length=4),
                                tradingsymbol: str = Query(min_length=1, max_length=64),
                                side: str = Query(min_length=3, max_length=4),
                                quantity: int = Query(gt=0, le=1_000_000),
                                product: str = Query(min_length=3, max_length=4),
                                price: float | None = Query(default=None)):
        """The margin one order of a contract needs (total, span, exposure, option_premium, fetched_at, source);
        503 with a fixed code when Kite cannot answer. No order is placed, modified or cancelled."""
        no_store = {"Cache-Control": "no-store"}
        try:
            order = order_of(exchange, tradingsymbol, side, quantity, product, price)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        try:
            return JSONResponse(await order_margin(data.kite, order), headers=no_store)
        except OrderMarginError as error:
            login = kite_login_headers() if error.code in (SESSION_INVALID, UNCONFIGURED) else {}
            return JSONResponse({"detail": error.code}, status_code=503, headers={**no_store, **login})
