"""T-2216 / T-2510 (slow list 31 Oct, off-market, eight deploys in a day): the ideas reads that were over budget for the
browser were 11-150 ms warm; the slow answers were each start's first reads. These tests pin the causes found on the
request path. Each failed on the old code. Fixed clock, counters of the expensive calls (no timing, no sleeps), SIMULATED
rows, no network."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import session_outcomes as so
from ideas import session_outcomes_router as sor
from ideas import startup_warm
from ideas.ideas import monitor


def test_session_outcomes_reuse_the_kept_tracker_positions(monkeypatch):
    """Old code: every session-outcomes read, even one answered from the kept report, first made its own Tracker
    positions round trip (up to 5 s while trades was starting). Now the one kept positions answer is shared."""
    asked = []

    async def tracker(url, timeout):
        asked.append(url)
        return {"items": []}, None
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    monkeypatch.setattr(so, "build", lambda store, date, costs, limit, positions=None, positions_reason=None:
                        {"as_of": "x", "items": [], "summary": {}})
    monkeypatch.setattr(sor, "_costs", lambda: None)
    monkeypatch.setattr(sor.clk, "monotonic", lambda: 5000.0)        # one moment: inside every keep window
    url = "http://tracker.t2216.test"                                # its own key in the shared kept answers
    app = FastAPI()
    app.include_router(sor.build_router(store=object(), tracker_url=url))
    app.state.read_version = lambda: 1
    with TestClient(app) as client:
        for _ in range(3):
            assert client.get("/api/ideas/session-outcomes").status_code == 200
    assert asked == [url]


def test_the_desk_config_and_the_system_batch_health_are_warmed_at_start_up():
    """Old code: the Desk's config read and the System page's batch-health read were the first reads after a start
    left cold (1.4 s and 522-583 ms in the browser; 11-58 ms and 74-154 ms warm)."""
    # T-3266: the Desk's config read went with the old Desk; its one prepared read is warmed instead
    assert ("desk_view", "/api/ideas/desk/view") in startup_warm.DESK_READS
    assert all(path != "/api/ideas/list/config" for _name, path in startup_warm.DESK_READS)
    assert ("batch_health", "/api/ideas/batch-health") in startup_warm.PAGE_READS
