"""T-3507: the broker's own open-positions read waits for the shared Kite slot in the urgent lane (kite_limits.yaml lanes:
server-positions), so a bulk burst in another service yields to it; its other reads keep the normal lane. SIMULATED Kite
only (a mock transport, no network). Old code: the broker's reads had no lane at the shared slot."""
from __future__ import annotations

import httpx
import kite_limiter

from src.services import broker_positions as bp


def _lanes_seen(monkeypatch, path):
    seen = []
    monkeypatch.setattr(bp, "_kite_wait", lambda family, account=None: seen.append(kite_limiter._LANE.get()))
    ok = httpx.Response(200, json={"status": "success", "data": {"net": [], "day": []}})
    with httpx.Client(transport=httpx.MockTransport(lambda request: ok)) as client:
        bp._get_once(client, path, {})
    return seen


def test_the_positions_read_waits_in_the_urgent_lane(monkeypatch):
    assert kite_limiter.lane_for("server-positions") == "urgent"
    assert _lanes_seen(monkeypatch, "/portfolio/positions") == ["urgent"]


def test_other_broker_reads_keep_the_normal_lane(monkeypatch):
    assert _lanes_seen(monkeypatch, "/gtt/triggers") == [None]
