"""T-3082: trades has no pass of its own, so its start begins the periodic glibc trim and its stop ends it. Old code: no
trim at all (session peaks 129 / 112 / 131 / 172 MiB on 3-6 Nov against a 192 MiB limit). No network, no clock."""
from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from shared import memory_trim
from trades.api import create_app
from trades.storage import TradeRepository


def test_the_service_start_begins_the_trim_and_its_stop_ends_it(tmp_path, monkeypatch):
    stops: list[threading.Event] = []
    real = memory_trim.start_periodic

    def spy(seconds, name):
        stops.append(real(seconds, name))
        return stops[-1]
    monkeypatch.setattr(memory_trim, "start_periodic", spy)
    with TestClient(create_app(TradeRepository(tmp_path / "tracker.sqlite3"))):
        assert len(stops) == 1 and not stops[0].is_set()
    assert stops[0].is_set()
