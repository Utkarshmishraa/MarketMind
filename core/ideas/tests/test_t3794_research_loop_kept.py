"""T-3794 (perf capture 17-19 Nov 2026: GET /api/ideas/research-loop 0.43-0.55 s at its median against 0.5 s).

Root cause: the answer is 4.9 MB (the research rule library's tiers per rule) built from files a night job writes; every
read built the whole view again and FastAPI encoded it on the event loop, where every other ideas read waited behind
it. The route now keeps the encoded answer while the IST day, its own owner writes and the input files are unchanged;
a moved file is served at once while one build replaces it; an owner write or a new day waits for its own build.

Fails on the old code: three reads built the view three times (below: once), and the route returned the dict for
FastAPI to encode on the loop (below: a ready Response). A stand-in view and files; a pinned clock; no network."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

import pytest
from fastapi import HTTPException, Response

from ideas import clock as clk
from ideas import research_loop
from ideas.clock import IST
from ideas.research_loop_router import build_router

AT = datetime(2026, 11, 18, 11, 0, tzinfo=IST)


class _Ledger:
    def __init__(self, path):
        self.database_path = path


@pytest.fixture()
def loop_route(tmp_path, monkeypatch):
    built: list[int] = []
    night = tmp_path / "latest.json"
    night.write_text("night 1", encoding="utf-8")

    def view(repo, store):
        built.append(1)
        return {"status": "OK", "build": len(built), "night": night.read_text(encoding="utf-8")}
    monkeypatch.setattr(research_loop, "view", view)
    monkeypatch.setattr(research_loop, "input_files", lambda store: [night])
    monkeypatch.setattr(research_loop, "reject", lambda repo, store, cid, by, reason: {"candidate_id": cid})
    router = build_router(None, tmp_path / "trading.sqlite3", ledger=_Ledger(tmp_path / "ledger.sqlite3"))
    routes = {(next(iter(r.methods)), r.path): r.endpoint for r in router.routes}
    return routes, router.kept_view, built, night


async def _read(routes) -> dict:
    answer = await routes[("GET", "/api/ideas/research-loop")]()
    assert isinstance(answer, Response) and answer.media_type == "application/json"   # encoded off the event loop
    return json.loads(answer.body)


def test_reads_on_unchanged_inputs_share_one_built_and_encoded_answer(loop_route):
    routes, kept, built, _night = loop_route

    async def run():
        return [await _read(routes) for _ in range(3)]
    with clk.use(clk.ManualClock(AT)):
        bodies = asyncio.run(run())
    assert len(built) == 1, "old: the 4.9 MB view was built and encoded again on every read"
    assert bodies == [{"status": "OK", "build": 1, "night": "night 1"}] * 3
    assert kept.stats == {"kept": 2, "stale": 0, "built": 1}


def test_a_moved_input_file_is_served_at_once_and_replaced_behind_the_read(loop_route):
    routes, kept, built, night = loop_route

    async def run():
        await _read(routes)
        night.write_text("night 2, longer", encoding="utf-8")
        served = await _read(routes)
        await kept.rebuilding["view"]
        return served, await _read(routes)
    with clk.use(clk.ManualClock(AT)):
        served, after = asyncio.run(run())
    assert served["night"] == "night 1" and after == {"status": "OK", "build": 2, "night": "night 2, longer"}
    assert len(built) == 2


def test_an_owner_write_and_a_new_day_wait_for_their_own_build(loop_route):
    routes, _kept, built, _night = loop_route
    clock = clk.ManualClock(AT)

    class _Owner:
        headers: dict = {}

    async def run():
        first = await _read(routes)
        await routes[("POST", "/api/ideas/research-loop/candidates/{candidate_id}/reject")](_Owner(), "4" * 16, None)
        after_write = await _read(routes)
        clock.advance(24 * 3600)
        return first, after_write, await _read(routes)
    with clk.use(clock), pytest.MonkeyPatch.context() as mp:
        mp.setattr("ideas.research_loop_router._owner", lambda request: "owner on this PC")
        first, after_write, next_day = asyncio.run(run())
    assert (first["build"], after_write["build"], next_day["build"]) == (1, 2, 3) and len(built) == 3


def test_a_view_that_cannot_be_built_is_still_said_unavailable(loop_route, monkeypatch):
    routes, _kept, _built, _night = loop_route

    def broken(repo, store):
        raise OSError("ledger unreadable")
    monkeypatch.setattr(research_loop, "view", broken)
    with clk.use(clk.ManualClock(AT)), pytest.raises(HTTPException) as refused:
        asyncio.run(_read(routes))
    assert refused.value.status_code == 503
