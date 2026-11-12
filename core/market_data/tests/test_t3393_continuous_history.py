"""T-3393 (owner 12 Nov 2026): Kite's continuous futures day history through market-data.

Old code: GET /api/market/historical/{token}/day had no ``continuous`` parameter (FastAPI ignored it) and the read went
through the held day pieces as the token's own bars, so the expired contracts' history could not be asked. Now
``continuous=true`` sends ONE Kite GET /instruments/historical/{token}/day with continuous=1 and oi=1 (Kite Connect v3
"Historical candle data", https://kite.trade/docs/connect/v3/historical/, retrieved 2026-11-12: day candles only), on
the bulk lane, never through or into the held day pieces, and the answer is labelled KITE_CONTINUOUS with its roll basis
and source. SIMULATED Kite (a fake async client), no network, no credentials beyond fixture strings."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from market_data import kite as kite_module
from market_data.kite import KiteClient
from shared.contracts import kite_history

TOKEN = 13238786   # SIMULATED live NIFTY future token
CANDLES = [["2019-01-31T00:00:00+0530", 10700.0, 10850.0, 10690.0, 10830.0, 1200, 25000],
           ["2026-11-11T00:00:00+0530", 24100.0, 24200.0, 24000.0, 24150.0, 900, 18000]]
RANGE = {"from": "2016-01-01 00:00:00", "to": "2026-11-12 23:59:59"}


class Kite:
    """SIMULATED Kite: answers the historical GET; records (path, params, lane) of every request."""

    def __init__(self):
        self.calls = []

    async def get(self, url, params=None, headers=None):
        path = url.split("api.kite.trade", 1)[-1]
        self.calls.append((path, dict(params or {}), kite_module.LANE.get()))
        return httpx.Response(200, json={"status": "success", "data": {"candles": CANDLES}})

    async def post(self, *args, **kwargs):   # pragma: no cover - a continuous read never posts
        raise AssertionError("no POST may be sent")


@pytest.fixture
def http(monkeypatch, tmp_path):
    import kite_limiter
    import market_data.api as insight_api
    from market_data.chain import InsightData
    from market_data.snapshots import SnapshotStore

    async def acquire(family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda *a, **k: ("key", "token"))
    kite = Kite()
    client = KiteClient(tmp_path, client=kite)
    app = insight_api.create_app(data=InsightData(client, ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False)
    return TestClient(app), kite, client


def test_continuous_day_read_is_one_labelled_kite_call_on_the_bulk_lane(http):
    app, kite, client = http
    response = app.get(f"/api/market/historical/{TOKEN}/day", params={**RANGE, "continuous": "true"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["candles"] == CANDLES and body["provider"] == "KITE"
    assert body["series"] == "KITE_CONTINUOUS" and body["live_token"] == TOKEN       # old code: no label
    assert body["roll_basis"] == kite_history.CONTINUOUS_ROLL_BASIS
    assert body["source"]["url"] == "https://kite.trade/docs/connect/v3/historical/"
    assert kite.calls == [(f"/instruments/historical/{TOKEN}/day",
                           {**RANGE, "continuous": 1, "oi": 1}, "bulk")]               # old code: no continuous param
    assert client.queue_granted == {"historical": 1}                                   # the shared limiter's family


def test_continuous_series_never_enters_the_held_day_pieces(http):
    app, kite, _ = http
    app.get(f"/api/market/historical/{TOKEN}/day", params={**RANGE, "continuous": "true"})
    app.get(f"/api/market/historical/{TOKEN}/day", params=RANGE)
    assert len(kite.calls) == 2 and "continuous" not in kite.calls[1][1]   # the token's own read asks Kite itself


@pytest.mark.parametrize("extra", [{"interval": "5minute"}, {"recheck": "true"}, {"close_reread": "true"}])
def test_continuous_is_day_only_and_never_a_recheck(http, extra):
    app, kite, _ = http
    interval = extra.pop("interval", "day")
    response = app.get(f"/api/market/historical/{TOKEN}/{interval}", params={**RANGE, "continuous": "true", **extra})
    assert response.status_code >= 400 and response.json()["status"] == "INVALID"
    assert kite.calls == []
