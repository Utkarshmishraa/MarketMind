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
from ideas.tests.test_t2435_outside_watchlist import ROWS, SYMBOL, env, quote, save  # noqa: F401 (fixture)


class CountingCatalogue:
    def __init__(self):
        self.loads = 0

    async def catalogue(self):
        self.loads += 1
        return ROWS


def _watchlist(db, catalogue):
    from ideas.outside_calls_router import build_router

    async def quote_read(contracts, wait):
        return {SYMBOL: quote(221)}
    app = FastAPI()
    app.include_router(build_router(db, watch_market=catalogue, quote_read=quote_read))
    return TestClient(app)


def test_the_watchlist_never_waits_for_the_instrument_catalogue_without_a_call_that_needs_it(env):  # noqa: F811
    """Old code: every watchlist read asked for the whole Kite instrument catalogue first (two market-data instrument
    lists and their parse on the first read after a start: 700-850 ms), also for an empty watchlist."""
    db, _ = env
    catalogue = CountingCatalogue()
    client = _watchlist(db, catalogue)
    assert client.get("/api/ideas/outside-calls/watchlist").json()["cards"] == []
    assert catalogue.loads == 0                                   # empty watchlist: no catalogue
    save(db)                                                      # saved from the search: carries its own contract
    (card,) = client.get("/api/ideas/outside-calls/watchlist").json()["cards"]
    assert card["price"] == 221 and catalogue.loads == 0


def test_a_pasted_call_without_a_saved_contract_still_reads_the_catalogue(env, monkeypatch):  # noqa: F811
    from ideas import outside_watchlist as ow
    db, _ = env
    save(db)
    saved = ow.contract_of_call
    # a pasted call: no saved contract, found in today's catalogue only
    monkeypatch.setattr(ow, "contract_of_call", lambda call, rows: saved(
        {k: v for k, v in call.items() if k != "instrument_token"}, rows))
    catalogue = CountingCatalogue()
    (card,) = _watchlist(db, catalogue).get("/api/ideas/outside-calls/watchlist").json()["cards"]
    assert catalogue.loads == 1 and card["price"] == 221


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
    assert ("config", "/api/ideas/ideas/config") in startup_warm.DESK_READS
    assert ("batch_health", "/api/ideas/batch-health") in startup_warm.PAGE_READS
