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


def test_the_desk_config_is_warmed_and_the_system_batch_health_is_a_prepared_part():
    """Old code: the Desk's config read and the System page's batch-health read were the first reads after a start
    left cold (1.4 s and 522-583 ms in the browser). T-3274: System's batch-health is built by the System views' own
    worker (when a job ends), so the start-up warm no longer builds it a second time."""
    from ideas.system_view.parts import ROUTES, VIEWS
    assert ("config", "/api/ideas/list/config") in startup_warm.DESK_READS
    assert all(path != "/api/ideas/batch-health" for _, path in startup_warm.WARM_READS)
    assert ROUTES["jobs"][0] == "/api/ideas/batch-health" and "jobs" in VIEWS["jobs"]
