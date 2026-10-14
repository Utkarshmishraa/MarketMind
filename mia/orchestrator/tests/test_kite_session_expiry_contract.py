"""T-763 (C-05): an expired Kite session must reach every caller of the shared Insight gateway.

Root cause: ``insight_data/api.py`` answers ``TOKEN_EXPIRED`` with HTTP 503 and body ``status: TOKEN_EXPIRED``, while
the callers detected only 401/403 (their tests faked Insight answering 403). Batches then logged per-symbol failures
instead of stopping with exit 77, and no "log in again" message reached the Orchestrator or the signal engine.

Each test builds the gateway's real response from Insight's own status map, so a future change of that mapping
cannot silently break the callers again. Mock transports only; no network, dummy credentials."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from insight_data.api import _STATUS_HTTP
from market_contracts.kite_session import TOKEN_EXPIRED, kite_session_expired
from orchestrator.candles import fetch_zerodha_candles
from replay_lab.kite_session import KiteSessionInvalid, raise_if_session_invalid
from signal_engine.warmup import HistoricalFetchError, RateLimiter, fetch_today_minutes

IST = timezone(timedelta(hours=5, minutes=30))


def expired_response() -> httpx.Response:
    """Exactly what insight_data's KiteError handler returns for an expired token."""
    return httpx.Response(_STATUS_HTTP[TOKEN_EXPIRED],
                          json={"detail": "Kite session expired: log in again from MIA Settings",
                                "status": TOKEN_EXPIRED, "provider": "KITE"},
                          request=httpx.Request("GET", "http://insight-data:8004/api/market/historical/1/minute"))


def client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_shared_rule_recognises_the_gateway_answer_and_direct_kite_rejections():
    assert kite_session_expired(_STATUS_HTTP[TOKEN_EXPIRED], {"status": TOKEN_EXPIRED})
    assert kite_session_expired(403, {"error_type": "TokenException"})
    assert kite_session_expired(401, None)
    # Other gateway outages are not a session problem: retrying or waiting can fix them.
    assert not kite_session_expired(503, {"status": "DISCONNECTED"})
    assert not kite_session_expired(503, None)
    assert not kite_session_expired(429, {"status": "error"})
    assert not kite_session_expired(200, {"status": TOKEN_EXPIRED})


def test_batch_jobs_stop_on_the_gateway_expired_answer():
    with pytest.raises(KiteSessionInvalid):
        raise_if_session_invalid(expired_response())


def test_batch_jobs_keep_retrying_ordinary_gateway_outages():
    raise_if_session_invalid(httpx.Response(503, json={"status": "DISCONNECTED"}))   # no exception


def test_orchestrator_candles_raise_the_login_message():
    async def go():
        async with client(lambda request: expired_response()) as c:
            now = datetime(2026, 10, 15, 4, 0, tzinfo=timezone.utc)
            return await fetch_zerodha_candles(c, "unused", "k", "t", 256265, "5m", now - timedelta(hours=1), now,
                                               strict=True)

    with pytest.raises(PermissionError, match="(?i)log in"):
        asyncio.run(go())


def test_signal_engine_marks_the_failure_as_an_invalid_session():
    async def go():
        async with client(lambda request: expired_response()) as c:
            return await fetch_today_minutes(c, "http://insight-data:8004", "", 256265, "NIFTY 50",
                                             datetime(2026, 10, 15, 9, 15, tzinfo=IST),
                                             datetime(2026, 10, 15, 9, 20, tzinfo=IST), RateLimiter(1000))

    with pytest.raises(HistoricalFetchError) as caught:
        asyncio.run(go())
    assert caught.value.session_invalid is True


def test_signal_engine_ordinary_failures_are_not_session_failures():
    async def go():
        async with client(lambda request: httpx.Response(503, json={"status": "DISCONNECTED"})) as c:
            return await fetch_today_minutes(c, "http://insight-data:8004", "", 256265, "NIFTY 50",
                                             datetime(2026, 10, 15, 9, 15, tzinfo=IST),
                                             datetime(2026, 10, 15, 9, 20, tzinfo=IST), RateLimiter(1000))

    with pytest.raises(HistoricalFetchError) as caught:
        asyncio.run(go())
    assert caught.value.session_invalid is False
