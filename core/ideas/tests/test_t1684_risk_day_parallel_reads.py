"""T-1684 (perf probe 24 Oct: GET /api/ideas/risk-day 647-876 ms on the System page, over its 500 ms budget).

Root cause: the read waited for the server's Kite margins read (cached 10 s on the server) and only then started the
Trade Tracker positions read (memo 2 s), so a read after both caches expired paid the two round trips one after the
other. Both now run at the same time (risk_budget_router.budget_and_legs). The fakes below each wait until the other
one has started: on the old sequential code the first never sees the second start and the read fails. SIMULATED inputs.
"""
from __future__ import annotations

import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import guardrails, risk_budget as rb, risk_budget_router as rbr
from shared.contracts import risk_config


def _paired_fakes(monkeypatch):
    started = {"margins": asyncio.Event(), "positions": asyncio.Event()}

    async def meet(mine: str, other: str):
        started[mine].set()
        await asyncio.wait_for(started[other].wait(), timeout=5)   # sequential reads never meet: TimeoutError

    async def budget():
        await meet("margins", "positions")
        cfg = risk_config.load_config()
        return cfg, rb.build_budget(cfg, None)

    async def legs(url):
        await meet("positions", "margins")
        return [], None

    async def positions(url):   # T-3563: risk-day reads the positions once (legs and pattern); option guide via legs
        await meet("positions", "margins")
        return {"items": [], "day": {}}, None
    monkeypatch.setattr(rbr, "current_budget", budget)
    monkeypatch.setattr(rbr, "fetch_legs", legs)
    monkeypatch.setattr(rbr, "fetch_positions", positions)
    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": False})
    return started


def test_risk_day_reads_margins_and_positions_at_the_same_time(monkeypatch):
    started = _paired_fakes(monkeypatch)
    app = FastAPI()
    app.include_router(rbr.build_router(tracker_url="http://127.0.0.1:8002"))
    response = TestClient(app).get("/api/ideas/risk-day")
    assert response.status_code == 200, response.text
    assert all(e.is_set() for e in started.values())
    body = response.json()
    assert "account" in body and "pattern" in body


def test_option_guide_daily_block_uses_the_same_parallel_read(monkeypatch):
    from ideas import option_guide_router
    _paired_fakes(monkeypatch)
    block = asyncio.run(option_guide_router._daily_block())
    assert block is not None   # None = the read failed (the old sequential reads time out here)
