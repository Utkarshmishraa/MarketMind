"""T-2362 follow-up (perf probe 30 Oct 16:08-05:01 IST: GET /api/orchestrator/backtest/families 3.1-5.1 s and the
Backtest page settled at 5.3 s, while a kept read answers in 60-300 ms).

Root cause: the kept page answer was dropped on ANY change of its input files (the gate store, its WAL, the trades
files, the certification report), so every read while a backtest run, the after-close chain or the night run was
writing them waited for a full rebuild of the family table, the by-regime splits and the recent windows. Now the route
answers such a read at once from the last good answer, marked ``rebuilding``, while ONE background build replaces it;
a new rule version or no answer yet is still built while the read waits. Counted here: builds, and whether the read's
answer came before its build (the old figures). SIMULATED cells and trades on a fixed calendar; no clock, no network."""
from __future__ import annotations

import asyncio

import httpx
from fastapi import FastAPI

from ideas import backtest_summary as bs
from ideas.tests.test_t2362_backtest_families_kept import _bump, _run, _setup

URL = "/api/orchestrator/backtest/families"


def _expectancy(body: dict) -> float:
    return body["families"][0]["expectancy_rs"]


def test_a_read_after_a_store_write_is_answered_from_the_kept_answer_while_one_build_replaces_it(tmp_path, monkeypatch):
    """Old code: the read after the write rebuilt while it waited (builds 2 at its answer, the new figures, no
    ``rebuilding``); two reads during a run's writes rebuilt twice."""
    store, state, days, trades_file = _setup(tmp_path, monkeypatch)
    router = bs.build_router()
    app = FastAPI()
    app.include_router(router)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            async def get() -> dict:
                response = await client.get(URL)
                assert response.status_code == 200
                return response.json()

            first = await get()
            assert state["builds"] == 1 and _expectancy(first) == -1.0 and "rebuilding" not in first
            assert (await get()) == first and state["builds"] == 1          # unchanged files: the kept answer

            _run(store, "v1", days[-1], 5.0)                                # a backtest run writes the store
            _bump(store.path)
            during = await asyncio.gather(get(), get())                     # two reads while it is rebuilt
            assert all(b.get("rebuilding") is True and _expectancy(b) == -1.0 for b in during), \
                "a read after a store write waited for the rebuild"
            await asyncio.gather(*list(router.families_kept.rebuilding.values()))
            assert state["builds"] == 2                                     # ONE background build for both reads
            after = await get()
            assert _expectancy(after) == 5.0 and "rebuilding" not in after and state["builds"] == 2

            _bump(trades_file)                                              # the night run rewrote its trades file
            assert (await get()).get("rebuilding") is True
            await asyncio.gather(*list(router.families_kept.rebuilding.values()))
            assert state["builds"] == 3

            state["version"] = "v2"                                         # a deploy changed the rule version
            fresh = await get()
            assert "rebuilding" not in fresh and state["builds"] == 4       # built while the read waited
    asyncio.run(scenario())


def test_a_stated_read_failure_is_never_kept_by_the_route(tmp_path, monkeypatch):
    store, state, days, trades_file = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(bs, "_recent_files", lambda: (tmp_path / "missing.jsonl", tmp_path / "missing2.jsonl", {}))
    router = bs.build_router()
    app = FastAPI()
    app.include_router(router)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for _ in range(2):
                body = (await client.get(URL)).json()
                assert body["recent"]["state"] == "UNAVAILABLE" and "rebuilding" not in body
            assert state["builds"] == 2 and router.families_kept.kept == {}
    asyncio.run(scenario())
