"""T-2943: market-data has no pass of its own, so its start begins the periodic glibc trim and its stop ends it. Old code:
no trim at all (160 -> 464 MB on 6 Nov, limit 640 MB). SIMULATED Kite client, no network, no clock."""
from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from market_data import api as insight_api
from market_data.chain import InsightData
from market_data.snapshots import SnapshotStore
from market_data.tests.test_health_token_state import ScriptedKite
from shared import memory_trim


def test_the_service_start_begins_the_trim_and_its_stop_ends_it(tmp_path, monkeypatch):
    stops: list[threading.Event] = []
    real = memory_trim.start_periodic

    def spy(seconds, name, after=None):
        stops.append(real(seconds, name, after))
        return stops[-1]
    monkeypatch.setattr(memory_trim, "start_periodic", spy)
    monkeypatch.setattr(insight_api, "read_session_credentials", lambda: ("key", "token"))
    app = insight_api.create_app(data=InsightData(ScriptedKite([]), ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                 record=False)
    with TestClient(app):
        assert len(stops) == 1 and not stops[0].is_set()
    assert stops[0].is_set()
