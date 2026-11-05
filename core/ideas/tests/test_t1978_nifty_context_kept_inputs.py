"""T-1978 / T-2411 (perf sweep 30 Oct: nifty-context 0.55-1.0 s in the session, ~60 ms alone).

Root cause: every read decoded the latest decision and scanned the idea store twice (today's ideas, every ACTIVE idea),
although those inputs change only with a new decision or an idea / inbox write. They are now kept per store version
split (read_flights.KeptAnswers): an unrelated write is answered from the kept inputs, a decision or idea change hint is
read again while the read waits. The card is still assembled per read.

Stand-in repo and store (SIMULATED rows), a real change bus; no network."""
from __future__ import annotations

import threading
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas.events import DecisionEvents
from ideas.ideas.series import IST
from ideas.nifty_context_router import build_router
from ideas.tests.test_runtime import make_settings
from ideas.tests.test_t409_nifty_context import _ctx, _idea

CARD = "/api/ideas/nifty-context"


def test_t1978_an_unrelated_write_reuses_the_kept_inputs_and_a_new_decision_reads_them_again(tmp_path):
    reads = {"decision": 0, "ideas": 0}
    release, started, finished = threading.Event(), threading.Event(), threading.Event()
    release.set()
    bus = DecisionEvents()
    version = {"file": 1}

    class Repo:
        def latest_nifty_context(self):   # T-2144: the recorded context (was the latest decision's)
            reads["decision"] += 1
            finished.clear()
            started.set()
            assert release.wait(timeout=10), "the held decision read was never released"
            finished.set()
            return _ctx("BEARISH")

    class Store:
        change_bus = bus

        def ideas(self, **kw):
            reads["ideas"] += 1
            return [_idea("PE", session=datetime.now(IST).date().isoformat())]

    class Insight:
        def answered(self, symbol):
            return False

        async def get(self, symbol, wait=True):
            return {"available": False, "reason": "INSIGHT_UNREACHABLE"}

    app = FastAPI()
    app.state.read_version = lambda: (bus.seq, version["file"])
    app.include_router(build_router(Repo(), Store(), make_settings(tmp_path / "r.db"), Insight()))
    with TestClient(app) as client:
        first = client.get(CARD).json()
        assert reads == {"decision": 1, "ideas": 2}
        version["file"] += 1                               # an unrelated commit moved the database file
        bus.change("monitor_changed", ["live:all"])        # and an unrelated hint moved the bus sequence
        release.clear()                                    # the store reads now stay in flight until released
        started.clear()
        again = client.get(CARD).json()                    # old code: waited here for a decision decode + two scans
        assert again["staged_nifty_ideas"] == first["staged_nifty_ideas"]
        assert started.wait(timeout=10) and not finished.is_set()   # answered while its background read is held
        release.set()                                      # the one background read finishes
        assert finished.wait(timeout=10)
        bus.change("nifty_context_recorded")               # a new context recorded: read while the read waits
        before = reads["decision"]
        client.get(CARD)
        assert reads["decision"] == before + 1 and finished.is_set()
