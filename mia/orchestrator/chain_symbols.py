"""T-1566: ask market-data for an option chain only for an underlying it serves.

market-data builds chains for the configured underlyings only (``insight_data.chain.InsightData.config``); any other
symbol is answered HTTP 400 "Unknown symbol" in about 1 ms. On 23 Oct the decisions service sent about 19,400 such
requests in one session (stock option ideas, the desk watch quote, the option guide), each one wasted and logged.
The three callers (``ideas.liquidity.fetch_chain``, ``market_context.MarketContext._fetch``, ``option_guide_router``)
now ask here first (``may_ask``):

* the served list comes from market-data itself (``GET /api/market/option-chain-symbols``): one background read per
  ``SERVED_TTL_SECONDS``, never on a caller's path (no caller waits for it; a slow market-data costs no extra deadline).
  decisions keeps no copy of the instrument config (one owner: market-data);
* while the list is unknown (first read still running, market-data down, an older build without the route) the caller
  asks as before, and a 400 "Unknown symbol" answer is remembered for that symbol for the rest of the IST day
  (``note_answer``), so it is asked at most once a session;
* an unserved symbol already had no chain (a 400 yields no chain data), so skipping the request changes no result.

T-1573: the list covers every market-data read built from a symbol's chain (``/api/oi/analytics/{symbol}``,
``/api/confluence/{symbol}``, T-1955's ``/api/market/option-context/{symbol}``: all 400 "Unknown symbol" for the same
symbols), so ``market_context`` asks nothing for an unserved symbol.

Read-only market data over loopback; no Kite call and no order endpoint.
"""
from __future__ import annotations

import asyncio
import os

from orchestrator import clock as clk

READ_ENV = "CHAIN_SYMBOLS_READ_ENABLED"
SERVED_PATH = "/api/market/option-chain-symbols"
SERVED_TTL_SECONDS = 600.0          # the list changes only with market-data's config (a restart); also the retry pace
READ_TIMEOUT_SECONDS = 2.0
NOT_SERVED = "CHAIN_NOT_SERVED"
NOT_SERVED_TEXT = "market-data builds option chains for index underlyings only; {symbol} has no chain"

_served: dict[str, tuple[float, frozenset | None]] = {}     # base -> (monotonic read time, symbols or None = unknown)
_reading: dict[str, asyncio.Future] = {}
_refused: dict[tuple[str, str], object] = {}                # (base, symbol) -> IST day of the 400 "Unknown symbol"


def read_enabled() -> bool:
    """CHAIN_SYMBOLS_READ_ENABLED (default on); orchestrator/tests/conftest.py turns the background read off so other
    tests' request lists stay exact (the refusal memory still works without it)."""
    return os.getenv(READ_ENV, "true").strip().lower() in {"1", "true", "yes"}


def reset() -> None:
    """Forget the served list, reads in flight and refusals (tests)."""
    _served.clear()
    _reading.clear()
    _refused.clear()


def _parse(status: int, body: object) -> frozenset | None:
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("symbols"), list):
        return None
    return frozenset(s.upper() for s in body["symbols"] if isinstance(s, str) and s)


async def refresh(base: str, client_factory) -> frozenset | None:
    """Read market-data's served chain symbols now and keep them (None = unknown, kept as unknown for the TTL)."""
    from orchestrator.loopback_url import within

    async def call():
        async with client_factory(READ_TIMEOUT_SECONDS) as client:
            response = await client.get(base + SERVED_PATH)
            return response.status_code, (response.json() if response.status_code == 200 else None)
    try:
        value = _parse(*await within(call(), READ_TIMEOUT_SECONDS))
    except Exception:   # noqa: BLE001 - an unreadable list is "unknown": callers ask as before
        value = None
    if value is not None or _served.get(base, (0.0, None))[1] is None:
        _served[base] = (clk.monotonic(), value)
    else:                                   # a failed re-read keeps the last good list (it changes only on a restart)
        _served[base] = (clk.monotonic(), _served[base][1])
    return _served[base][1]


def served(base: str, client_factory) -> frozenset | None:
    """The served list as last read (None = unknown). An absent or expired one starts ONE background re-read on the
    running loop; the caller never waits for it."""
    hit = _served.get(base)
    if (hit is None or clk.monotonic() - hit[0] >= SERVED_TTL_SECONDS) and read_enabled():
        task = _reading.get(base)
        loop = asyncio.get_running_loop()
        if task is None or task.done() or task.get_loop() is not loop:
            task = _reading[base] = loop.create_task(refresh(base, client_factory))
            task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never an unretrieved-exception warning
    return hit[1] if hit else None


def may_ask(symbol: str, base: str, client_factory) -> bool:
    """False when a chain request for ``symbol`` would be a 400 "Unknown symbol" (not in market-data's served list, or
    refused today): the caller then has no chain, as it had after the 400, without asking. Must run on an event loop."""
    symbol = (symbol or "").upper()
    if _refused.get((base, symbol)) == clk.today():
        return False
    symbols = served(base, client_factory)
    return symbols is None or symbol in symbols


def note_answer(symbol: str, base: str, status: int, detail: object = None) -> None:
    """Remember a 400 "Unknown symbol" for the rest of the IST day (any other answer is not a refusal)."""
    if status == 400 and str(detail or "").startswith("Unknown symbol"):
        _refused[(base, (symbol or "").upper())] = clk.today()


def detail_of(response) -> object:
    """The ``detail`` of an error body, None when it is unreadable."""
    try:
        body = response.json()
    except Exception:   # noqa: BLE001 - a non-JSON error body has no detail
        return None
    return body.get("detail") if isinstance(body, dict) else None
