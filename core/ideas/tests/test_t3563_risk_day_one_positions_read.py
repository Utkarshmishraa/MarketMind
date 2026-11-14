"""T-3563 / T-3564 (perf probe 14 Nov 05:55-07:56 IST: GET /api/ideas/risk-day 0.6-2.4 s, 7.9 s on 13 Nov, while the
other reads of the same pages took under 200 ms).

Root cause: the day legs (fetch_legs) and the loss pattern (loss_pattern) each read the Tracker positions through
KEPT_POSITIONS, and a failed read is never kept, so while the Tracker did not answer one risk-day read waited for it
twice, one after the other. One positions read now feeds both. Call count, no wall clock. SIMULATED inputs.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import guardrails, risk_budget as rb, risk_budget_router as rbr
from ideas.ideas import monitor
from shared.contracts import risk_config

ON = {"enabled": True, "trades_per_day": None, "cooldown_after_loss_minutes": 30, "losses_in_a_row": 3,
      "flip_window_minutes": 30, "day_loss_rupees": None}


def _client(monkeypatch, answer):
    calls = []

    async def budget():
        cfg = risk_config.load_config()
        return cfg, rb.build_budget(cfg, None)

    async def positions(url, timeout):
        calls.append(url)
        return answer
    rbr.KEPT_POSITIONS.reset()
    monkeypatch.setattr(rbr, "current_budget", budget)
    monkeypatch.setattr(monitor, "tracker_positions", positions)
    monkeypatch.setattr(guardrails, "load", lambda path=None: ON)
    app = FastAPI()
    app.include_router(rbr.build_router(tracker_url="http://127.0.0.1:8002"))
    return TestClient(app), calls


def test_a_failed_tracker_read_is_asked_once_per_risk_day_read(monkeypatch):
    client, calls = _client(monkeypatch, (None, "Trade Tracker unreachable (ConnectTimeout)"))
    try:
        body = client.get("/api/ideas/risk-day").json()
    finally:
        rbr.KEPT_POSITIONS.reset()
    assert len(calls) == 1                                               # old code: 2 (legs, then the pattern)
    assert body["pattern"]["status"] == "UNKNOWN"                        # the unknown stays unknown, with its reason
    assert "ConnectTimeout" in body["pattern"]["reason"]
    assert "ConnectTimeout" in body["unavailable"]["used"]


def test_a_good_tracker_read_feeds_legs_and_pattern(monkeypatch):
    client, calls = _client(monkeypatch, ({"items": [], "day": {}}, None))
    try:
        body = client.get("/api/ideas/risk-day").json()
    finally:
        rbr.KEPT_POSITIONS.reset()
    assert len(calls) == 1
    assert body["used"] == 0 and body["pattern"]["status"] != "UNKNOWN"
