"""Kite is the one provider of the Insight data service (T-150, owner 20 Oct); T-1166 removed the data-source selector.
SIMULATED Kite payloads; no network."""
import asyncio
from datetime import datetime

import pytest

from insight_data import chain as chain_mod
from insight_data.chain import InsightData
from insight_data.providers import KITE, KiteSource
from insight_data.tests.test_insight_data import NOW, FakeKite


@pytest.fixture
def source(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    return KiteSource(InsightData(FakeKite(), ttl=0))


def test_every_payload_names_its_provider_and_keeps_its_feed_label(source):
    chain = asyncio.run(source.option_chain("NIFTY"))
    oi = asyncio.run(source.oi_analytics("NIFTY"))
    active = asyncio.run(source.active_strikes("NIFTY"))
    for body in (chain, oi, active):
        assert body["provider"] == KITE
        assert "source_selection" not in body            # old code: every payload named a selected data type
    assert chain["source"].startswith("KITE_")


def test_the_selector_routes_are_gone(source, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from insight_data import api as insight_api
    from insight_data.snapshots import SnapshotStore
    monkeypatch.setattr(insight_api, "read_session_credentials", lambda: (None, None))
    client = TestClient(insight_api.create_app(data=source.data, store=SnapshotStore(tmp_path / "s.db"), record=False,
                                               sources=source))
    assert client.get("/api/sources").status_code == 404                  # old code: 200 with a selection
    assert client.post("/api/sources", json={"data_type": "option_chain", "provider": KITE},
                       headers={"Origin": "http://localhost:3000"}).status_code in (404, 405)
    status = client.get("/api/provider/status").json()
    assert status["provider"] == KITE and "selected_sources" not in status
    assert not (tmp_path / "sources.json").exists()
