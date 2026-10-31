"""T-2509 (owner decision 31 Oct 2026: "ALLOW Kite's margin calculation in the read-only allowlist"): the margin one
lot of a contract needs, from Kite's order-margin CALCULATION. Calculation only: no order is placed, modified or
cancelled, and nothing on the account changes.

The one approved Kite calculation (KITE_CALCULATION below, with its primary source): ``POST /margins/orders``, Kite
Connect v3 "Margin calculation" (https://kite.trade/docs/connect/v3/margins/, retrieved 2026-10-31): "Calculates
margins for each order considering the existing positions and open orders"; the body is a JSON list of order-shaped
objects (exchange, tradingsymbol, transaction_type, variety, product, order_type, quantity, price, trigger_price); the
answer per order carries span, exposure, option_premium, additional, ... and ``total``. It is POST only because Kite
takes the list as a JSON body; it is a calculation like GET /user/margins/equity, never an order. The guard
tests/ops/test_t2498_no_order_path.py allows exactly this path in exactly this file and nothing else.

Same rails as the equity margins read (margins_service.py): the ``kite_auth_service`` credentials through
``broker_positions._headers`` (a development PC has none: KITE_NOT_CONFIGURED, it never logs in, CLAUDE.md), the shared
per-key ``kite_limiter`` budget (family ``other``), the one shared Kite client, fixed outcome codes (no Kite body or
exception text reaches the answer or the log) and a short in-process cache per (contract, side, quantity, product,
price) so a Desk refresh does not ask Kite again (a load control, not a market number). Only four numbers are kept:
total, span, exposure, option_premium.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime

import httpx

from src.services import broker_positions as bp

IST = bp.IST   # the server's one IST zone (broker_positions)
log = logging.getLogger(__name__)

# The ONE Kite write-method call MarketMind makes, and it is a calculation (owner 31 Oct 2026). Primary source:
KITE_CALCULATION = {
    "method": "POST", "path": "/margins/orders",
    "source": {"url": "https://kite.trade/docs/connect/v3/margins/",
               "title": "Margin calculation - Kite Connect 3 / API documentation", "retrieved": "2026-10-31"},
    "decision": "owner 31 Oct 2026 (T-2509): allowed in the read-only allowlist; calculation only, no order"}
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


def _calculate(order: dict, client: httpx.Client | None) -> dict:
    try:
        headers = bp._headers()
    except bp.KiteUnconfigured:
        raise OrderMarginError(UNCONFIGURED) from None
    client = client or bp.kite_client()
    path = KITE_CALCULATION["path"]
    try:
        bp._kite_wait(bp._family(path))   # the shared per-key budget (kite_limiter); a caller waits, never refused
        response = client.post(f"{bp._base()}{path}", json=[order], headers=headers)
    except httpx.HTTPError:
        raise OrderMarginError(UNAVAILABLE) from None
    if response.status_code == 403:
        raise OrderMarginError(SESSION_INVALID)
    if response.status_code != 200:
        raise OrderMarginError(UNAVAILABLE)
    try:
        body = response.json()
    except ValueError:
        raise OrderMarginError(UNAVAILABLE) from None
    if not isinstance(body, dict) or body.get("status") != "success":
        raise OrderMarginError(UNAVAILABLE)
    return normalise(body.get("data"))


_lock = threading.Lock()
_cache: dict[tuple, dict] = {}   # key -> {"at": monotonic seconds, "value": dict} or {"at": ..., "error": code}


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def order_margin(order: dict, client: httpx.Client | None = None, now=time.monotonic) -> dict:
    """The kept numbers for one order. Raises OrderMarginError(code). At most one Kite call per order shape per
    CACHE_SECONDS (errors included)."""
    key = tuple(order[k] for k in ("exchange", "tradingsymbol", "transaction_type", "product", "quantity", "price"))
    with _lock:
        hit = _cache.get(key)
        if hit and now() - hit["at"] < CACHE_SECONDS:
            if "error" in hit:
                raise OrderMarginError(hit["error"])
            return dict(hit["value"])
    try:
        value = _calculate(order, client)
    except OrderMarginError as error:
        with _lock:
            _cache[key] = {"at": now(), "error": error.code}
        log.warning("kite_order_margin status=%s", error.code)
        raise
    with _lock:
        _cache[key] = {"at": now(), "value": value}
        if len(_cache) > CACHE_MAX:   # bounded: drop what has expired (a Desk asks for a handful of contracts)
            for old in [k for k, v in _cache.items() if now() - v["at"] >= CACHE_SECONDS]:
                del _cache[old]
    log.info("kite_order_margin status=%s", OK)
    return dict(value)
