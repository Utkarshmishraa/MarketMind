"""T-3510 (round 2b review, 13 Nov 2026): market-data's chain builder kept every session day's previous-session OI
forever and its background loads had no done-callback (a failure other than KiteError vanished), and every engine tick
read opened a new httpx.AsyncClient. Now the previous OI is held for the newest PREV_OI_DAYS_HELD session days, a failed
load is logged (insight_prev_oi_failed), and one engine client serves every read and is closed by the app's lifespan.
SIMULATED Kite and engine, answered in memory: no network, no Kite, no orders."""
from __future__ import annotations

import asyncio
import logging
from datetime import date

import httpx
from fastapi.testclient import TestClient

from market_data import chain
from market_data.chain import InsightData


class Kite:
    last_error = None

    async def historical(self, *_a, **_k):
        raise RuntimeError("SIMULATED: not a KiteError")


def test_a_failed_prev_oi_load_is_logged_not_lost(caplog):
    data = InsightData(Kite(), ttl=3.0)

    async def run():
        data._ensure_prev_oi("2026-11-12", ["101"], date(2026, 11, 12))
        task = data._prev_oi_tasks["2026-11-12"]
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(0)                      # scheduling only: the done-callback runs
    with caplog.at_level(logging.WARNING, logger="market_data.chain"):
        asyncio.run(run())
    events = [r for r in caplog.records if getattr(r, "log_event", None) == "insight_prev_oi_failed"]
    assert events and events[0].log_fields == {"session_day": "2026-11-12", "error": "RuntimeError"}


def test_only_the_newest_session_days_previous_oi_is_held():
    data = InsightData(Kite(), ttl=3.0)
    data._prev_oi.update({("2026-11-09", "1"): 4, ("2026-11-10", "1"): 5, ("2026-11-11", "1"): 6,
                          ("2026-11-12", "1"): 7})
    data._ensure_prev_oi("2026-11-12", ["1"], date(2026, 11, 12))   # all held: no load is started
    assert chain.PREV_OI_DAYS_HELD == 2
    assert sorted(data._prev_oi) == [("2026-11-11", "1"), ("2026-11-12", "1")]   # old code: all four days kept
    assert data._prev_oi_tasks == {}


def test_one_engine_client_serves_every_read_and_is_closed(monkeypatch):
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005")
    made = []
    real = httpx.AsyncClient

    class Counted(real):
        def __init__(self, *a, **k):
            made.append(1)
            super().__init__(*a, **k)

    async def answer(self, request):
        return httpx.Response(200, json={"ws": {"connected": True}, "ticks": {}})
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    monkeypatch.setattr(chain.httpx, "AsyncClient", Counted)
    data = InsightData(Kite(), ttl=3.0)

    async def run():
        for _ in range(3):
            assert await data.engine_ticks([7]) == {"ws": {"connected": True}, "ticks": {}}
        client = data._engine_client
        await data.aclose()
        return client
    client = asyncio.run(run())
    assert len(made) == 1                           # old code: one client per read (3)
    assert client.is_closed and data._engine_client is None


def test_the_app_lifespan_closes_the_engine_client(tmp_path):
    import market_data.api as insight_api
    from market_data.snapshots import SnapshotStore
    data, closed = InsightData(Kite(), ttl=3.0), []

    async def aclose():
        closed.append(True)
    data.aclose = aclose
    app = insight_api.create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False)
    with TestClient(app):
        assert closed == []
    assert closed == [True]
