"""T-150 data-source selector. SIMULATED Kite payloads; no network. Owner 20 Oct: the remote (Fyers-backed) Insight
server is decommissioned, so Kite through this service is the one provider and a request for the old one is refused."""
import asyncio
import json
from datetime import datetime

import pytest

from insight_data import chain as chain_mod
from insight_data import providers as prov
from insight_data.chain import InsightData
from insight_data.providers import KITE, KiteProvider, ProviderError, SelectionStore, SourceRouter
from insight_data.tests.test_insight_data import NOW, FakeKite


@pytest.fixture
def router(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(prov, "credentials", lambda: ("key", "token"))
    return SourceRouter([KiteProvider(InsightData(FakeKite(), ttl=0))], SelectionStore(tmp_path / "sources.json"))


def test_default_is_kite_and_every_payload_names_its_provider(router):
    assert router.selection() == {t: KITE for t in prov.DATA_TYPES}
    chain = asyncio.run(router.option_chain("NIFTY"))
    oi = asyncio.run(router.oi_analytics("NIFTY"))
    active = asyncio.run(router.active_strikes("NIFTY"))
    for body in (chain, oi, active):
        assert body["provider"] == KITE and body["source_selection"] == {"data_type": "option_chain", "provider": KITE}
    assert chain["source"].startswith("KITE_")


def test_only_kite_can_be_selected_and_the_old_remote_is_refused(router, tmp_path):
    for name in ("INSIGHT_REMOTE", "NSE"):
        with pytest.raises(ProviderError):
            asyncio.run(router.select("option_chain", name))
    with pytest.raises(ProviderError):
        asyncio.run(router.select("greeks", KITE))
    assert router.selection() == {t: KITE for t in prov.DATA_TYPES}
    asyncio.run(router.select("history", KITE))            # choosing the current provider again changes nothing
    again = SourceRouter(list(router.providers.values()), SelectionStore(tmp_path / "sources.json"))
    assert again.selection()["history"] == KITE


def test_a_saved_choice_of_the_removed_remote_reads_as_kite(router, tmp_path):
    (tmp_path / "old.json").write_text(json.dumps({"selection": {"option_chain": "INSIGHT_REMOTE"}}), encoding="utf-8")
    old = SourceRouter(list(router.providers.values()), SelectionStore(tmp_path / "old.json"))
    chain = asyncio.run(old.option_chain("NIFTY"))
    assert chain["provider"] == KITE


def test_sources_api_lists_kite_only_and_keeps_the_cross_site_guard(router, tmp_path):
    from fastapi.testclient import TestClient

    from insight_data.api import create_app
    from insight_data.snapshots import SnapshotStore
    app = create_app(data=router.providers[KITE].data, store=SnapshotStore(tmp_path / "s.db"), record=False,
                     sources=router)
    client = TestClient(app)
    body = client.get("/api/sources").json()
    assert body["selection"]["option_chain"] == KITE
    assert {p["name"] for p in body["providers"]} == {KITE}
    assert client.post("/api/sources", json={"data_type": "option_chain", "provider": KITE},
                       headers={"Origin": "http://evil.example"}).status_code == 403
    ok = client.post("/api/sources", json={"data_type": "option_chain", "provider": KITE}, headers={"Origin": "http://localhost:3000"})
    assert ok.status_code == 200 and ok.json()["selected"] == KITE
    assert client.post("/api/sources", json={"data_type": "option_chain"}).status_code == 400
    assert client.post("/api/sources", json={"data_type": "option_chain", "provider": "INSIGHT_REMOTE"},
                       headers={"Origin": "http://localhost:3000"}).status_code >= 400
