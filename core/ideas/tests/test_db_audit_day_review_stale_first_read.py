"""DB audit 17 Nov 2026 (GET /api/ideas/day-review p50 1.5 s, p95 6.5 s on 16 Nov): when a session's kept body on disk
was out of date (in session its carried-over ideas still get events; after a restart nothing is in memory), the read
rebuilt the body in Python while the owner waited. Now the read answers at once with the last kept body, labelled
stale with when it was built, and the fresh body is built behind it.

Fails on the old code: view() has no ``stale_ok`` and the router's read rebuilds before it answers.
SIMULATED stores, a ManualClock, no network."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import FastAPI

from backtest.core import recorded
from ideas import clock as clk
from ideas import day_review as dr
from ideas import day_review_router
from ideas.tests.test_t1594_day_review import NEXT_0915, session, stores
from ideas.tests.test_t236_session_outcomes import DAY
from ideas.tests.test_t2891_settled_session_reads import _stamps, counting_build


def _sources(monkeypatch) -> None:   # bars not on Kite history: the kept body follows its files' state
    monkeypatch.setattr(dr, "bar_sources", lambda symbols, day: {
        "status": "OK", "symbols": {s: {"source": recorded.RECORDED_LIVE, "words": "x"} for s in symbols if s}})


def test_an_out_of_date_kept_body_is_served_labelled_and_never_rebuilt_on_the_read(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    files = {"v": "a"}
    _stamps(monkeypatch, files)
    _sources(monkeypatch)
    dr.invalidate()
    with clk.use(clk.ManualClock(NEXT_0915)):
        first = dr.view(s, ledger, marks, DAY, costs_cfg=None)
        assert first["kept"].get("stale") is None
        dr.invalidate()                                         # a restart: nothing in memory
        files["v"] = "b"                                        # the kept body is out of date
        stale = dr.view(s, ledger, marks, DAY, costs_cfg=None, stale_ok=True)
        assert len(calls) == 1                                  # answered from the kept body, no build
        assert stale["kept"]["stale"] is True and stale["kept"]["built_at"] == NEXT_0915.isoformat()
        assert stale["kept"]["basis"] == dr.STALE_BASIS
        assert [c["idea_id"] for c in stale["cards"]] == [c["idea_id"] for c in first["cards"]]
        fresh = dr.view(s, ledger, marks, DAY, costs_cfg=None)  # the build behind it
        assert len(calls) == 2 and fresh["kept"].get("stale") is None
        assert dr.view(s, ledger, marks, DAY, costs_cfg=None, stale_ok=True)["kept"].get("stale") is None
    dr.invalidate()


def test_the_router_answers_stale_at_once_and_builds_the_fresh_body_behind_it(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    files = {"v": "a"}
    _stamps(monkeypatch, files)
    _sources(monkeypatch)
    monkeypatch.setattr(dr, "fill_kept", lambda *a, **k: 0)
    dr.invalidate()
    app = FastAPI()
    app.include_router(day_review_router.build_router(s, tmp_path / "i.sqlite3", ledger=ledger, feedback=marks))

    async def reads():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await c.get(f"/api/ideas/day-review?session={DAY.isoformat()}")
            dr.invalidate()
            files["v"] = "b"
            served = (await c.get(f"/api/ideas/day-review?session={DAY.isoformat()}")).json()
            builds_at_answer = len(calls)
            await asyncio.gather(*(t for t in asyncio.all_tasks() if t is not asyncio.current_task()))
            again = (await c.get(f"/api/ideas/day-review?session={DAY.isoformat()}")).json()
        return served, builds_at_answer, again

    with clk.use(clk.ManualClock(NEXT_0915)):
        served, builds_at_answer, again = asyncio.run(reads())
    assert served["kept"]["stale"] is True and builds_at_answer == 1   # old code: built while the read waited
    assert len(calls) == 2                                             # the fresh body, built behind the read
    assert again["kept"].get("stale") is None
    dr.invalidate()
