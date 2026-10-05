"""Fresh quote of an idea's contract at approval time (T-252 / trading-domain finding 6).

The risk gate's spread / volume / open-interest checks read ``context["quote"]``; with no quote they are UNAVAILABLE
and, being advisory, never affect the verdict. This is the missing producer: one read of the Kite ``/quote``
endpoint through the Orchestrator's existing market-data path (the shared ``manager.client`` and credentials; no new
Kite client, no order endpoints). Failures return an ``error`` quote, never raise, so the inbox always loads.

Wiring (the router's ``annotate_gate`` is another workstream's file)::

    quote = await liquidity.fetch_option_quote(service, item_or_idea["contract"])
    context = {**context, "quote": liquidity.gate_quote(quote)}      # None when the quote is unavailable
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone

_log = logging.getLogger(__name__)
CACHE: dict[str, tuple[float, dict]] = {}


def _ttl() -> float:
    try:
        return max(0.0, float(os.getenv("IDEAS_QUOTE_TTL_SECONDS", "10")))
    except ValueError:
        return 10.0


def parse_quote(payload: dict, instrument: str) -> dict:
    """Normalise one Kite quote entry; missing sides stay None (never zero, so a check reads UNAVAILABLE not PASS)."""
    entry = ((payload or {}).get("data") or {}).get(instrument)
    if not isinstance(entry, dict):
        return {"error": "no quote returned for the instrument"}
    depth = entry.get("depth") or {}

    def best(side: str):
        rows = depth.get(side) or []
        price = rows[0].get("price") if rows and isinstance(rows[0], dict) else None
        return float(price) if price else None
    last = entry.get("last_price")
    return {"instrument": instrument, "bid": best("buy"), "ask": best("sell"),
            "volume": entry.get("volume") if entry.get("volume") is not None else entry.get("volume_traded"),
            "oi": entry.get("oi"), "ltp": float(last) if last else None, "source": "KITE_QUOTE",
            "fetched_at": datetime.now(timezone.utc).isoformat()}


def gate_quote(quote: dict | None) -> dict | None:
    """The shape ``risk_gate`` reads (bid / ask / volume / oi / ltp), or None when there is no usable quote."""
    if not quote or quote.get("error"):
        return None
    return {k: quote.get(k) for k in ("bid", "ask", "volume", "oi", "ltp")}


async def fetch_option_quote(service, contract: dict | None) -> dict:
    symbol = (contract or {}).get("tradingsymbol")
    if not symbol:
        return {"error": "idea has no contract"}
    instrument = f"{(contract or {}).get('exchange') or 'NFO'}:{symbol}"
    cached = CACHE.get(instrument)
    if cached and time.monotonic() - cached[0] < _ttl():
        return cached[1]
    key, access = service.manager.zerodha_credentials()
    if not key or not access:
        return {"error": "Kite credentials unavailable"}
    try:
        limiter = getattr(service, "quote_limiter", None)
        if limiter is not None:
            await limiter.wait()
        response = await service.manager.client.get(
            f"{service.settings.zerodha_api_base_url}/quote", params=[("i", instrument)],
            headers={"X-Kite-Version": "3", "Authorization": f"token {key}:{access}"})
        if response.status_code in (401, 403):
            return {"error": f"Kite access token rejected (HTTP {response.status_code})"}
        response.raise_for_status()
        quote = parse_quote(response.json(), instrument)
    except Exception as exc:   # network, HTTP, JSON: the gate then reports UNAVAILABLE for the quote checks
        _log.warning("idea_quote_failed instrument=%s error=%s", instrument, type(exc).__name__)
        return {"error": f"quote unavailable ({type(exc).__name__})"}
    if not quote.get("error"):
        CACHE[instrument] = (time.monotonic(), quote)
    return quote
