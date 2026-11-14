"""T-3383 (compliance: owner 30 Oct no public broadcast; SEBI RA review 12 Nov): the Charts view carries the ideas priced
on the chart (entry, stop, targets) only on the owner's request, the web front door's owner-read mark. Fails on the old
code, which served the ideas part to anyone. SIMULATED body; no Kite, no network."""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

SERVER = Path(__file__).resolve().parents[1]
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

from src.controllers import holdings_controller as hc  # noqa: E402

IDEA = {"idea_id": "SIM-1", "symbol": "NIFTY", "entry": 120.0, "stop": 100.0, "targets": [140.0]}
VIEW = {"chart": {"status": "AVAILABLE", "candles": [{"time": 1, "close": 100}]},
        "alerts": {"status": "AVAILABLE", "reason": "", "items": [IDEA]}, "disclaimer": "SIMULATED"}


def _client(monkeypatch) -> TestClient:
    async def fake_chart_view(response, *, mine, **query):
        assert mine is False
        return {**VIEW, "alerts": {**VIEW["alerts"], "items": list(VIEW["alerts"]["items"])}}
    monkeypatch.setattr(hc, "_chart_view", fake_chart_view)
    app = FastAPI()
    app.include_router(hc.router)
    return TestClient(app)


def test_a_request_without_the_owner_mark_gets_the_chart_but_no_ideas(monkeypatch):
    client = _client(monkeypatch)
    for headers in ({}, {hc.OWNER_READ_HEADER: "0"}, {hc.OWNER_READ_HEADER: "yes"}):
        body = client.get("/zerodha/chart/view", params={"symbol": "NIFTY"}, headers=headers).json()
        assert body["chart"] == VIEW["chart"]   # the data stays
        assert body["alerts"] == {"status": "PRIVATE", "reason": hc.OWNER_ONLY_LINE, "items": []}
        assert "SIM-1" not in str(body)


def test_the_owner_gets_the_ideas_part(monkeypatch):
    body = _client(monkeypatch).get("/zerodha/chart/view", params={"symbol": "NIFTY"},
                                    headers={hc.OWNER_READ_HEADER: "1"}).json()
    assert body["alerts"]["items"] == [IDEA]


def test_the_mark_name_matches_the_front_door():
    source = (SERVER.parents[0] / "web" / "lib" / "owner-private.mjs").read_text(encoding="utf-8")
    assert f"OWNER_READ_HEADER = '{hc.OWNER_READ_HEADER}'" in source
    assert f"OWNER_ONLY_LINE = '{hc.OWNER_ONLY_LINE}'" in source
