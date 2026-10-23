"""DF-4 / T-808 phase 2: option-idea quotes from the signal engine's Kite WebSocket (tier C, contracts).

The engine holds the ONE Kite WebSocket (https://kite.trade/docs/connect/v3/websocket/, read 8 Oct 2026). Reading
``/ticks/latest?tokens=...&tier=C`` leases the contracts on it for 30 s (renewed by every Desk read) in full mode, whose
packets carry the best bid / ask (market depth), day volume and open interest. A contract whose latest packet has all
four, received within ``IDEAS_WS_QUOTE_MAX_AGE_SECONDS`` (default 10 s), is returned in the Insight option-quote shape
with source ``KITE_WS_LIVE``, so ``build_quote`` runs every liquidity check unchanged on it (live source, exchange-time
age, two-sided book, volume and OI in lots). Anything else (no token, first read before the subscription lands,
an ltp-only packet, a refused lease, the engine unreachable) is simply absent and the caller asks Insight's REST batch
as before: this module never decides a verdict, never invents a field and never calls Kite itself.
"""
from __future__ import annotations

import contextvars
import logging
import os

from market_observability.incidents import IncidentLog
from orchestrator import clock as clk

_log = logging.getLogger(__name__)
MAX_TOKENS = 200          # the engine's /ticks/latest limit per request
SOURCE = "KITE_WS_LIVE"
_INCIDENTS = IncidentLog(_log, "idea_ws_quote_failed", monotonic=lambda: clk.monotonic())   # T-1290: one WARN per outage, not one per read
# T-1290: why THIS task's last fetch got no answer from the engine (None = it answered, or nothing was asked), so the
# caller can tell an engine read failure (timeout, refused) from "no fresh complete book yet" without a new return shape.
LAST_FAILURE: contextvars.ContextVar[str | None] = contextvars.ContextVar("idea_ws_quote_failure", default=None)


def _max_age() -> float:
    try:
        return max(0.0, float(os.getenv("IDEAS_WS_QUOTE_MAX_AGE_SECONDS", "10")))
    except ValueError:
        return 10.0


def _base() -> str:
    from orchestrator.loopback_url import require_loopback
    return require_loopback(os.getenv("SIGNAL_ENGINE_URL"), "http://127.0.0.1:8005", "SIGNAL_ENGINE_URL")


def _token(contract: dict) -> int | None:
    t = contract.get("instrument_token")
    if isinstance(t, bool):
        return None
    if isinstance(t, int) and 0 < t < 10**12:
        return t
    if isinstance(t, str) and t.isdigit() and len(t) <= 12 and int(t) > 0:
        return int(t)
    return None


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") else None


def to_quote(tradingsymbol: str, contract: dict, tick: dict, max_age: float) -> dict | None:
    """Pure: one engine watch tick as an Insight option quote, or None when it is not a complete, fresh book."""
    if not isinstance(tick, dict):
        return None
    ltp, bid, ask = _num(tick.get("ltp")), _num(tick.get("bid")), _num(tick.get("ask"))
    volume, oi, age = _num(tick.get("volume")), _num(tick.get("oi")), _num(tick.get("age_s"))
    if None in (ltp, bid, ask, volume, oi, age) or age > max_age or not tick.get("exchange_ts"):
        return None
    return {"tradingsymbol": tradingsymbol, "source": SOURCE, "timestamp": tick["exchange_ts"],
            "lot_size": contract.get("lot_size"), "strike": contract.get("strike"),
            "option_type": contract.get("option_type"),
            "leg": {"tradingsymbol": tradingsymbol, "bidprice": bid, "askPrice": ask, "lastPrice": ltp,
                    "totalTradedVolume": volume, "openInterest": oi,
                    # T-976: the engine's last-trade stamp when its tick carries one (signal_engine collector); absent
                    # otherwise, and the card then says the WebSocket quote has no last-trade time (never invented)
                    **({"lastTradeTime": tick["last_trade_ts"]} if tick.get("last_trade_ts") else {})}}


async def fetch(contracts: dict[str, dict], client_factory=None, timeout: float = 1.5) -> dict[str, dict]:
    """{tradingsymbol: quote} for the contracts the WebSocket can answer now. Never raises; {} on any trouble."""
    by_token: dict[int, str] = {}
    for symbol, contract in contracts.items():
        if isinstance(contract, dict) and (tok := _token(contract)) is not None and len(by_token) < MAX_TOKENS:
            by_token.setdefault(tok, symbol)
    LAST_FAILURE.set(None)
    if not by_token:
        return {}
    from orchestrator.loopback_url import service_client, within

    async def call():
        # T-1349: the shared TLS context (no CA-bundle load on the loop) and a total deadline for the whole read
        async with (client_factory or service_client)(timeout) as client:
            response = await client.get(f"{_base()}/ticks/latest",
                                        params={"tokens": ",".join(str(t) for t in sorted(by_token)), "tier": "C"})
            return response.json() if response.status_code == 200 else None
    try:
        body = await within(call(), timeout)
    except Exception as exc:   # noqa: BLE001 - the REST batch answers instead
        LAST_FAILURE.set(type(exc).__name__)
        _INCIDENTS.failed("", type(exc).__name__)
        return {}
    _INCIDENTS.recovered("")
    ticks = body.get("ticks") if isinstance(body, dict) and isinstance(body.get("ticks"), dict) else {}
    out, max_age = {}, _max_age()
    for tok, symbol in by_token.items():
        if (quote := to_quote(symbol, contracts[symbol], ticks.get(str(tok)), max_age)) is not None:
            out[symbol] = quote
    return out
