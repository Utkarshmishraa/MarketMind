"""Owner 16 Nov 2026 (testers see every page but System): the Charts view carries the ideas priced on the chart (entry,
stop, targets) for every reader, with or without the front door's owner-read mark. Fails on the T-3383 code, which
withheld the ideas part without the mark. SIMULATED body; no Kite, no network."""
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


def test_every_reader_gets_the_chart_and_its_ideas(monkeypatch):
    async def fake_chart_view(response, *, mine, **query):
        assert mine is False
        return {**VIEW, "alerts": {**VIEW["alerts"], "items": list(VIEW["alerts"]["items"])}}
    monkeypatch.setattr(hc, "_chart_view", fake_chart_view)
    app = FastAPI()
    app.include_router(hc.router)
    client = TestClient(app)
    for headers in ({}, {"x-marketmind-owner-read": "1"}):
        body = client.get("/zerodha/chart/view", params={"symbol": "NIFTY"}, headers=headers).json()
        assert body["chart"] == VIEW["chart"]
        assert body["alerts"]["items"] == [IDEA]
    assert not hasattr(hc, "withhold_ideas")
