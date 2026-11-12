"""T-3393: GET /api/kite/basket-margin on market-data, Kite's basket-margin CALCULATION for a hedge or spread.

Old code: no such route (404) and no basket calculation; only one order's margin could be asked, which cannot show the
hedge benefit. SIMULATED Kite (a fake async client), no network, no credentials beyond fixture strings. The safety part:
the only Kite request is one POST to /margins/basket with consider_positions and mode=compact; nothing of Kite's error
text leaks."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from market_data import basket_margin as bm
from market_data import kite as kite_module
from market_data.kite import KiteClient

LEGS = ["NFO:NIFTY26NOVFUT:BUY:75:NRML", "NFO:NIFTY26NOV24000PE:BUY:75:NRML:120.5"]
ANSWER = {"initial": {"total": 190000.0, "span": 150000.0}, "final": {"total": 61000.25, "span": 40000.0},
          "orders": [{"tradingsymbol": "NIFTY26NOVFUT", "total": 180000.0, "pnl": {"realised": 31337.5}},
                     {"tradingsymbol": "NIFTY26NOV24000PE", "total": 10000.0}],
          "charges": {"total": 424242.0}}


class Kite:
    def __init__(self, status=200):
        self.status, self.calls = status, []

    async def get(self, url, params=None, headers=None):   # pragma: no cover - the basket read never GETs
        raise AssertionError("no GET expected")

    async def post(self, url, json=None, headers=None):
        self.calls.append((url.split("api.kite.trade", 1)[-1], json))
        if self.status != 200:
            return httpx.Response(self.status, json={"status": "error", "message": "secret-upstream",
                                                     "error_type": "InputException"})
        return httpx.Response(200, json={"status": "success", "data": ANSWER})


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
    bm.clear_cache()

    def make(kite):
        app = insight_api.create_app(data=InsightData(KiteClient(tmp_path, client=kite), ttl=0),
                                     store=SnapshotStore(tmp_path / "s.db"), record=False)
        return TestClient(app)
    yield make
    bm.clear_cache()


def test_one_basket_post_and_the_hedge_benefit_back(http):
    kite = Kite()
    response = http(kite).get("/api/kite/basket-margin", params={"leg": LEGS})
    assert response.status_code == 200, response.text                 # old code: 404 (no route)
    body = response.json()
    assert body["initial"] == 190000.0 and body["final"] == 61000.25 and body["benefit"] == 128999.75
    assert body["legs"] == [{"tradingsymbol": "NIFTY26NOVFUT", "total": 180000.0},
                            {"tradingsymbol": "NIFTY26NOV24000PE", "total": 10000.0}]
    assert body["consider_positions"] is True and body["source"] == "KITE_BASKET_MARGINS"
    assert "424242" not in response.text and "31337" not in response.text
    [(path, sent)] = kite.calls
    assert path == "/margins/basket?consider_positions=true&mode=compact"
    assert [o["tradingsymbol"] for o in sent] == ["NIFTY26NOVFUT", "NIFTY26NOV24000PE"]
    assert sent[1]["order_type"] == "LIMIT" and sent[1]["price"] == 120.5 and sent[0]["order_type"] == "MARKET"


def test_positions_can_be_left_out(http):
    kite = Kite()
    http(kite).get("/api/kite/basket-margin", params={"leg": LEGS, "consider_positions": "false"})
    assert kite.calls[0][0] == "/margins/basket?consider_positions=false&mode=compact"


@pytest.mark.parametrize("legs", [[LEGS[0]], [LEGS[0], "NFO:X:HOLD:75:NRML"], [LEGS[0], "NFO:NIFTY26NOVFUT:BUY"]])
def test_a_bad_basket_is_refused_before_kite(http, legs):
    kite = Kite()
    assert http(kite).get("/api/kite/basket-margin", params={"leg": legs}).status_code == 422
    assert kite.calls == []


def test_kite_refusal_is_a_fixed_code(http):
    response = http(Kite(status=400)).get("/api/kite/basket-margin", params={"leg": LEGS})
    assert response.status_code == 503 and response.json() == {"detail": bm.UNAVAILABLE}
    assert "secret-upstream" not in response.text
