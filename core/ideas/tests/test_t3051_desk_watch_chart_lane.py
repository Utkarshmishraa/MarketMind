"""T-3051: the owner's Desk watch chart read Kite under the bulk candle refresh's caller tag (``orchestrator-candles``), so it
queued behind every bulk read, and asked history for today although the stream holds the contract. Now it has its own
tag (normal lane) and goes through the one bar path. SIMULATED; no Kite, no network; a fixed bar window."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ideas import bar_source
from ideas.api import WATCH_CHART_CALLER, create_app
from ideas.market_client import MarketClient
from ideas.storage import Repository
from ideas.tests.test_runtime import make_settings
from kite_limiter import lane_for

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc


def test_the_desk_chart_is_in_the_normal_lane():
    assert lane_for(WATCH_CHART_CALLER) == "normal"
    assert lane_for("orchestrator-candles") == "bulk"


def test_the_caller_tag_reaches_market_data():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("X-MarketMind-Caller"))
        return httpx.Response(200, json={"provider": "KITE", "candles": []})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            start = datetime(2026, 10, 23, 9, 15, tzinfo=IST)
            await bar_source.insight_history(client, strict=False, caller=WATCH_CHART_CALLER)(1, "5m", start, start)
            await bar_source.insight_history(client, strict=False)(1, "5m", start, start)
    asyncio.run(go())
    assert seen == [WATCH_CHART_CALLER, "orchestrator-candles"]


@pytest.fixture
def app(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url="http://127.0.0.1:9")
    market = MarketClient(settings, httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    from ideas.watch_market import WatchMarket

    async def resolve(self, token):
        return {"exchange": "NFO" if token == 2 else "NSE", "symbol": "X", "token": token}
    monkeypatch.setattr(WatchMarket, "resolve", resolve)
    import ideas.option_charts as option_charts
    monkeypatch.setattr(option_charts, "chart_projection", lambda c, i, tf: {"candles": [1], "timeframe": tf})
    import ideas.api as api_module
    monkeypatch.setattr(api_module, "chart_projection", lambda c, i, tf: {"candles": [1], "timeframe": tf})
    return create_app(settings, Repository(settings.database_path), market=market)


@pytest.mark.parametrize("token,is_option", [(1, False), (2, True)])
def test_the_chart_reads_through_the_one_bar_path_with_its_own_tag(app, monkeypatch, token, is_option):
    seen = []
    closed = bar_source.Candle(datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 1, 1, 0, 5, tzinfo=UTC), 1.0, 1.0, 1.0, 1.0, 0,
                               True, "5m")

    async def read_candles(token, interval, start, end, *, history, engine=None, client=None, caller="other", **option):
        seen.append({"token": token, "caller": caller, "engine": engine, "option": option, "client": client})
        return [closed]
    monkeypatch.setattr(bar_source, "read_candles", read_candles)
    with TestClient(app) as client:
        response = client.get(f"/api/ideas/watch/chart?instrument_token={token}&timeframe=5m")
    assert response.status_code == 200, response.text
    assert seen[0]["caller"] == WATCH_CHART_CALLER
    assert seen[0]["engine"] is app.state.ideas_service.engine_bars
    assert bool(seen[0]["option"]) is is_option
