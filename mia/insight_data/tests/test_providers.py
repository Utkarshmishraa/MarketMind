"""T-150 data-source selector. SIMULATED Kite and SIMULATED remote Insight payloads; no network."""
import asyncio
import json
from datetime import datetime

import httpx
import pytest

from insight_data import chain as chain_mod
from insight_data import providers as prov
from insight_data.chain import InsightData
from insight_data.providers import (INSIGHT_REMOTE, KITE, KiteProvider, ProviderError, RemoteInsightProvider,
                                    SelectionStore, SourceRouter)
from insight_data.tests.test_insight_data import NOW, FakeKite

REMOTE = "http://remote.test"   # SIMULATED remote Insight base URL


def _remote_chain():
    """SIMULATED remote chain: OI in lots, no exchange timestamp, expiry as the remote labels it."""
    def side(ltp, oi, chg):
        return {"lastPrice": ltp, "change": 1.0, "pChange": 1.0, "openInterest": oi, "changeinOpenInterest": chg,
                "totalTradedVolume": 10, "impliedVolatility": 12.0, "bidprice": ltp - 0.5, "askPrice": ltp + 0.5}
    return {"symbol": "NIFTY", "spot_price": 22421.95, "atm_strike": 22400.0, "expiry": "2026-10-06",
            "pcr": 9.99, "max_pain": 1.0, "source": "FYERS_LIVE",
            "strikes": [{"strikePrice": k, "expiryDate": "2026-10-06", "CE": side(100.0, ce, 2), "PE": side(90.0, pe, -1)}
                        for k, ce, pe in ((22350.0, 10, 30), (22400.0, 20, 20), (22450.0, 40, 10))]}


def _remote(fail: bool = False) -> RemoteInsightProvider:
    def handler(request: httpx.Request):
        if fail:
            return httpx.Response(502)
        path = request.url.path
        if path == "/api/market/option-chain/NIFTY":
            return httpx.Response(200, json=_remote_chain())
        if path == "/api/fyers/status":
            return httpx.Response(200, json={"is_configured": True, "has_token": True, "token_valid": True,
                                             "client_id": "SECRET-ish", "last_error": None})
        if path == "/api/market/indices":
            return httpx.Response(200, json={"source": "MARKET_CLOSED", "indices": []})
        if path == "/api/option-chart/candles/NIFTY":
            return httpx.Response(200, json={"success": True, "data": {"candles": [{"time": "09:15", "oi": 3}],
                                                                       "source": "FYERS_LIVE"}})
        return httpx.Response(404)
    remote = RemoteInsightProvider(REMOTE, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)), ttl=0)
    remote.lot_sizes = {"NIFTY": 65}
    return remote


@pytest.fixture
def router(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(prov, "credentials", lambda: ("key", "token"))
    return SourceRouter([KiteProvider(InsightData(FakeKite(), ttl=0)), _remote()], SelectionStore(tmp_path / "sources.json"))


def test_default_is_kite_and_every_payload_names_its_provider(router):
    assert router.selection() == {t: KITE for t in prov.DATA_TYPES}
    chain = asyncio.run(router.option_chain("NIFTY"))
    oi = asyncio.run(router.oi_analytics("NIFTY"))
    active = asyncio.run(router.active_strikes("NIFTY"))
    for body in (chain, oi, active):
        assert body["provider"] == KITE and body["source_selection"] == {"data_type": "option_chain", "provider": KITE}
    assert chain["source"].startswith("KITE_")


def test_remote_chain_is_converted_labelled_and_recomputed(router):
    asyncio.run(router.select("option_chain", INSIGHT_REMOTE))
    chain = asyncio.run(router.option_chain("NIFTY"))
    assert chain["provider"] == INSIGHT_REMOTE and chain["source"] == "FYERS_LIVE"
    assert chain["oi_unit"] == "contracts" and chain["oi_conversion"]["lot_size"] == 65
    atm = next(r for r in chain["strikes"] if r["strikePrice"] == 22400.0)
    assert atm["CE"]["openInterest"] == 20 * 65 and atm["CE"]["changeinOpenInterest"] == 2 * 65
    assert chain["pcr"] == round(60 / 70, 3)                       # MIA's formula, not the remote's 9.99
    assert chain["upstream_reported"]["pcr"] == 9.99
    assert chain["timestamp"] is None                              # never invented
    assert "client_id" not in chain["upstream_feed"]               # only non-secret feed flags are kept
    oi = asyncio.run(router.oi_analytics("NIFTY"))
    assert oi["provider"] == INSIGHT_REMOTE and oi["walls"]["support_strike"] == 22350.0
    # other data types are untouched by this switch
    assert router.selection()["indices"] == KITE and router.selection()["history"] == KITE


def test_selection_persists_with_history_and_validates(router, tmp_path):
    result = asyncio.run(router.select("history", INSIGHT_REMOTE))
    assert result["changed"] and result["previous"] == KITE and result["warning"] is None
    again = SourceRouter(list(router.providers.values()), SelectionStore(tmp_path / "sources.json"))
    assert again.selection()["history"] == INSIGHT_REMOTE
    saved = json.loads((tmp_path / "sources.json").read_text(encoding="utf-8"))
    assert saved["history"][-1]["from"] == KITE and saved["history"][-1]["to"] == INSIGHT_REMOTE
    candles = asyncio.run(again.option_candles("NIFTY", None, "CE", "5minute"))
    assert candles["provider"] == INSIGHT_REMOTE and candles["data"]["candles"][0]["oi"] == 3 * 65
    with pytest.raises(ProviderError):
        asyncio.run(router.select("instruments", INSIGHT_REMOTE))   # remote has no contract-facts API
    with pytest.raises(ProviderError):
        asyncio.run(router.select("option_chain", "NSE"))
    with pytest.raises(ProviderError):
        asyncio.run(router.select("greeks", KITE))


def test_unconfigured_remote_cannot_be_selected(router):
    router.providers[INSIGHT_REMOTE].base_url = None
    with pytest.raises(ProviderError) as exc:
        asyncio.run(router.select("indices", INSIGHT_REMOTE))
    assert exc.value.status == "UNCONFIGURED" and router.selection()["indices"] == KITE


def test_failing_selected_source_never_falls_back_to_kite(router):
    router.providers[INSIGHT_REMOTE] = _remote(fail=True)
    asyncio.run(router.select("option_chain", INSIGHT_REMOTE))
    with pytest.raises(ProviderError) as exc:
        asyncio.run(router.oi_analytics("NIFTY"))
    assert exc.value.provider == INSIGHT_REMOTE


def test_sources_api_and_cross_site_guard(router, tmp_path):
    from fastapi.testclient import TestClient

    from insight_data.api import create_app
    from insight_data.snapshots import SnapshotStore
    app = create_app(data=router.providers[KITE].data, store=SnapshotStore(tmp_path / "s.db"), record=False,
                     sources=router)
    client = TestClient(app)
    body = client.get("/api/sources").json()
    assert body["selection"]["option_chain"] == KITE
    assert {p["name"] for p in body["providers"]} == {KITE, INSIGHT_REMOTE}
    assert client.post("/api/sources", json={"data_type": "option_chain", "provider": INSIGHT_REMOTE},
                       headers={"Origin": "http://evil.example"}).status_code == 403
    ok = client.post("/api/sources", json={"data_type": "option_chain", "provider": INSIGHT_REMOTE},
                     headers={"Origin": "http://localhost:3000"})
    assert ok.status_code == 200 and ok.json()["selected"] == INSIGHT_REMOTE
    assert client.post("/api/sources", json={"data_type": "option_chain"}).status_code == 400
    oi = client.get("/api/oi/analytics/NIFTY").json()
    assert oi["provider"] == INSIGHT_REMOTE and oi["timeline"] == [] and oi["timeline_status"].startswith("UNAVAILABLE")
