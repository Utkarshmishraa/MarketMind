"""Audit E-008 (C2): a failed Kite history request (429 / 5xx / transport error) is not "no new bars".

``fetch_zerodha_candles`` returned [] on any error and the idea service merged that as a successful fetch: the symbol
counted as refreshed (stale bars evaluated as current) and a ``replace`` merge wiped the cached bars. Now the strict path
raises KiteHistoryError: the cache keeps its bars, the symbol is skipped for that pass and a warning names it. The
non-strict default (charts, pipeline) still returns []."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from ideas.candles import KiteHistoryError, fetch_zerodha_candles
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.service import IdeasService

TOKEN = 408065
NOW = datetime(2026, 10, 8, 11, 0, tzinfo=IST)


def _client(status: int | None):
    def handler(request):
        if status is None:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(status, json={"status": "error", "message": "Too many requests"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _service(client):
    manager = SimpleNamespace(client=client, zerodha_credentials=lambda: ("key", "token"))
    settings = SimpleNamespace(zerodha_api_base_url="https://api.kite.invalid")
    svc = IdeasService(settings, manager, None, None)
    svc.token_names = {TOKEN: "INFY"}
    return svc


def _cached_bars(svc, start, n=6):
    bars = [Bar(start + timedelta(minutes=5 * i), 100.0, 101.0, 99.0, 100.5, 10) for i in range(n)]
    svc.cache.merge(TOKEN, "5m", start, bars, replace=True)
    return bars


@pytest.mark.parametrize("status", [429, 503, None])
def test_strict_fetch_raises_and_default_still_returns_empty(status):
    async def run():
        async with _client(status) as client:
            kw = dict(client=client, instrument_token=TOKEN, interval="5m", from_dt=NOW - timedelta(hours=1), to_dt=NOW)
            assert await fetch_zerodha_candles(**kw) == []
            with pytest.raises(KiteHistoryError):
                await fetch_zerodha_candles(**kw, strict=True)
    asyncio.run(run())


def test_t3589_a_timeout_with_no_text_still_names_its_error(caplog):
    """Old code (owner log 14 Nov): 'Kite candle fetch error for token 3419905 interval 1m:' and nothing after it, since
    an httpx timeout's text is empty. Now the line names the error."""
    def handler(request):
        raise httpx.ReadTimeout("", request=request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_zerodha_candles(client=client, instrument_token=TOKEN, interval="1m",
                                               from_dt=NOW - timedelta(hours=1), to_dt=NOW)
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(run()) == []
    lines = [r.getMessage() for r in caplog.records if "Kite candle fetch error" in r.getMessage()]
    assert lines and lines[0].endswith(": ReadTimeout")


@pytest.mark.parametrize("earlier_start", [False, True])   # incremental window / full replace window
def test_failed_history_keeps_the_cache_and_skips_the_symbol(caplog, earlier_start):
    async def run():
        async with _client(429) as client:
            svc = _service(client)
            cached_start = NOW - timedelta(hours=2)
            bars = _cached_bars(svc, cached_start)
            start = cached_start - timedelta(hours=1) if earlier_start else cached_start
            done = await svc._prefetch([(TOKEN, "5m", start)], NOW, urgent=True)
            return svc, bars, done
    with caplog.at_level(logging.WARNING):
        svc, bars, done = asyncio.run(run())
    assert done == [False]                                               # skipped this pass, not "refreshed"
    assert svc.cache.bars(TOKEN, "5m", NOW - timedelta(days=1)) == bars  # cache untouched (a replace merge wiped it)
    assert any("idea_history_failed" in r.getMessage() and "INFY" in r.getMessage() for r in caplog.records)
