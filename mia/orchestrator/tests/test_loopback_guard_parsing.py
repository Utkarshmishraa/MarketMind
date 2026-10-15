"""Loopback SSRF guards parse the URL (audit): a string-prefix test accepted http://127.0.0.1.evil.example and
http://localhost.evil.example. Every guard now uses orchestrator.loopback_url (scheme http/https, exact host)."""
import asyncio

import httpx
import pytest
from fastapi import FastAPI

from orchestrator import personal_closed_router, personal_prices_router, risk_budget_router
from orchestrator.loopback_url import is_internal_service_url, is_loopback_url

EVIL = ["http://127.0.0.1.evil.example", "http://127.0.0.1.evil.example:8004", "http://localhost.evil.example/x",
        "http://127.0.0.1@evil.example", "ftp://127.0.0.1:8004"]
GOOD = ["http://127.0.0.1:8004", "http://localhost:8002/api", "https://[::1]:8005"]


@pytest.mark.parametrize("url", EVIL)
def test_evil_hosts_are_not_loopback(url):
    assert not is_loopback_url(url)
    for module in (risk_budget_router, personal_closed_router, personal_prices_router):
        assert module._loopback(url) is False, (module.__name__, url)


@pytest.mark.parametrize("url", GOOD)
def test_real_loopback_urls_pass(url):
    for module in (risk_budget_router, personal_closed_router, personal_prices_router):
        assert module._loopback(url) is True, (module.__name__, url)


def test_personal_and_risk_routers_share_the_canonical_url_guard():
    for module in (risk_budget_router, personal_closed_router, personal_prices_router):
        assert module._loopback is is_internal_service_url


def test_canonical_url_guard_rejects_non_string_values():
    assert not is_internal_service_url(None)
    assert not is_internal_service_url(object())


def test_compose_services_are_private_internal_origins_not_loopback(monkeypatch):
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    url = "http://tracker:8002"
    assert is_internal_service_url(url)
    assert not is_loopback_url(url)
    for module in (risk_budget_router, personal_closed_router, personal_prices_router):
        assert module._loopback(url)


class _Recorder:
    urls: list[str] = []

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, *a, **kw):
        _Recorder.urls.append(str(url))
        raise httpx.ConnectError("not in tests")


@pytest.fixture
def recorder(monkeypatch):
    _Recorder.urls = []
    monkeypatch.setattr(httpx, "AsyncClient", _Recorder)
    return _Recorder


def test_option_guide_falls_back_to_the_local_insight_for_an_evil_host(recorder):
    from orchestrator.option_guide_router import build_router
    app = FastAPI()
    app.include_router(build_router(insight_base_url=EVIL[0], cfg={}, day_source=None))

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with _real_client(transport) as c:
            return await c.get("/api/orchestrator/option-guide", params={"side": "BUY", "stop": 100})
    asyncio.run(run())
    assert recorder.urls and all(u.startswith("http://127.0.0.1:8004/") for u in recorder.urls), recorder.urls


_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _real_client(transport):
    return _REAL_ASYNC_CLIENT(transport=transport, base_url="http://127.0.0.1:8001")


def test_card_risk_refuses_an_evil_engine_url(monkeypatch, recorder):
    from orchestrator.ideas import card_risk
    monkeypatch.setenv("SIGNAL_ENGINE_URL", EVIL[0])
    assert asyncio.run(card_risk.indicators("NIFTY")) is None
    assert recorder.urls == []


def test_picks_engine_base_falls_back_to_loopback():
    from orchestrator.ideas.picks import PicksService
    svc = PicksService.__new__(PicksService)
    svc.engine_url = EVIL[0]
    assert svc._base() == "http://127.0.0.1:8005"
    svc.engine_url = "http://127.0.0.1:9"
    assert svc._base() == "http://127.0.0.1:9"


def test_market_context_base_falls_back_to_loopback():
    from orchestrator import market_context as mc
    ctx = mc.MarketContext(dict(mc.load_config(), insight_url=EVIL[0]))
    assert ctx._base("insight_url", mc.INSIGHT_ENV, "http://127.0.0.1:8004") == "http://127.0.0.1:8004"
    ok = mc.MarketContext(dict(mc.load_config(), insight_url="http://127.0.0.1:8114/"))
    assert ok._base("insight_url", mc.INSIGHT_ENV, "http://127.0.0.1:8004") == "http://127.0.0.1:8114"


def test_t791_card_price_age_uses_the_warm_up_tick_time(monkeypatch):
    """T-791: while the engine warms up, /indicators serves the latest tick with ltp_at; the card ages it from that."""
    from orchestrator.ideas import card_risk
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005")
    body = {"as_of": "2026-10-15T10:55:00+05:30", "tf": {},
            "price": {"ltp": 1712.4, "ltp_source": "live tick (indicators warming up)", "ltp_at": "2026-10-15T05:24:58+00:00"}}

    def handler(request):
        return httpx.Response(200, json=body)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kw))
    got = asyncio.run(card_risk.indicators("HDFCBANK"))
    assert got["ltp"] == 1712.4 and got["as_of"] == "2026-10-15T05:24:58+00:00"
