"""T-2263 / T-2251 (live 29 Oct: in the session ~15 Desk reads finished together at ~1 s, session outcomes p95 3.3 s
while it answers alone in ~0.15 s, observed signals p95 1.5 s).

Three shared causes, each pinned here on SIMULATED fixtures with no network, no Kite and no orders:
* session outcomes kept its built report under a key holding the whole Tracker body, whose prices move on every tick,
  so no read in the session reused it; the key is now the match inputs the report reads (personal_match.match_inputs);
* the Tracker positions list (~170 KB) was read and parsed (on the event loop) once per read model of a Desk load; GET
  read models now join an identical read in flight, the parse runs in a worker thread, and the worker pass and the
  user's link actions keep their own read;
* the observed-signals build decoded payloads, walked stops, assembled rows and computed hit rates on the event loop,
  and FastAPI encoded its body there; that work now runs in worker threads, with the same bytes out."""
from __future__ import annotations

import asyncio
import json
import threading
from datetime import timedelta

import httpx
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from ideas import observed_signals as ob
from ideas import session_outcomes as so
from ideas import session_outcomes_router as sor
from ideas.ideas import monitor, personal_match
from ideas.observed_signals_router import build_router as build_observed_router
from ideas.tests.test_monitor_links import _no_gate, at, env  # noqa: F401  (fixture)
from ideas.tests.test_t236_session_outcomes import ACT, DAY, T1, make
from ideas.tests.test_t333_observed_signals import OPEN_AT, Feed, add, live, no_memo, run_app  # noqa: F401
from ideas.tests.test_t566_inbox_diet import client  # noqa: F401  (fixture)

OUTCOMES = "/api/ideas/session-outcomes"


def held(ltp: float, pnl: float, pid: str = "P1") -> dict:
    """A SIMULATED Tracker position; only its price fields change between reads."""
    return {"id": pid, "tradingsymbol": "X26OCT105CE", "side": "BUY", "opened_at": "2026-10-06T10:30:00+05:30",
            "status": "OPEN", "quantity": 65, "ltp": ltp, "unrealised_pnl": pnl, "as_of": f"10:3{int(ltp) % 10}"}


# ── session outcomes: kept per match inputs, not per tick ─────────────────────────────────────────────────────────

def test_match_inputs_ignore_prices_and_match_reads_nothing_else():
    a, b = [held(100.0, 0.0)], [held(131.5, 2047.5)]
    assert personal_match.match_inputs(a) == personal_match.match_inputs(b)
    assert personal_match.match_inputs(None) is None
    assert personal_match.match_inputs([held(1, 1, "P2")]) != personal_match.match_inputs(a)
    rows = [{"idea_id": "WIN", "kind": "OPTION", "symbol": "X", "side": "BUY", "contract": {"tradingsymbol": "X26OCT105CE"},
             "events": [{"type": "ACTIVATED", "at": "2026-10-06T10:20:00+05:30"}]}]
    assert personal_match.match(rows, a, DAY)["WIN"]["state"] == "MATCHED"
    assert personal_match.match(rows, a, DAY) == personal_match.match(rows, b, DAY)


def test_a_price_tick_on_a_held_position_reuses_the_kept_report_with_the_same_bytes(client, monkeypatch):  # noqa: F811
    c, store = client
    # held positions are today's: DAY is read as the open session here, not as a settled one (T-2939 keeps a settled
    # session's report on its own data stamp, and the Tracker's positions never match a settled session)
    monkeypatch.setattr(sor, "_settled_stamp", lambda _store, _session: None)
    store.save_ideas([make("WIN", [ACT, T1], "ACTIVE")])
    feed = {"positions": [held(100.0, 0.0)]}

    async def positions(url):
        return [dict(p) for p in feed["positions"]], None
    monkeypatch.setattr(sor, "_positions", positions)
    calls = []
    real = so.build
    monkeypatch.setattr(so, "build", lambda *a, **k: calls.append(1) or real(*a, **k))
    first = c.get(OUTCOMES, params={"date": DAY.isoformat()})
    feed["positions"] = [held(131.5, 2047.5)]            # the next tick: price and P&L only
    again = c.get(OUTCOMES, params={"date": DAY.isoformat()})
    assert first.status_code == again.status_code == 200
    assert len(calls) == 1, "old code keyed the kept report on the whole Tracker body: every tick rebuilt it"
    assert "kept;dur=" in again.headers["Server-Timing"]
    assert again.content == first.content
    # the kept bytes equal a fresh build on the ticked positions, apart from the build instant (as_of)
    fresh = json.loads(sor.json_body(sor.slim(real(store, DAY, sor._costs(), 500, positions=feed["positions"]))).body)
    kept = again.json()
    assert {k: v for k, v in kept.items() if k != "as_of"} == {k: v for k, v in fresh.items() if k != "as_of"}
    feed["positions"] = [held(131.5, 2047.5), held(90.0, -650.0, "P2")]   # a new position IS a match input
    c.get(OUTCOMES, params={"date": DAY.isoformat()})
    assert len(calls) == 2


# ── the Tracker positions read: one in flight per Desk load, parsed off the loop ────────────────────────────────────

def tracker_transport(monkeypatch, body: dict, delay: float = 0.05) -> list[str]:
    asked: list[str] = []

    async def handle(self, request):
        asked.append(str(request.url))
        await asyncio.sleep(delay)   # the reads overlap (event-loop time, no wall-clock assertion)
        return httpx.Response(200, json=body)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    return asked


def test_concurrent_read_model_tracker_reads_share_one_request_and_parse_off_the_loop(monkeypatch):
    body = {"items": [held(100.0, 0.0)], "day": {"trades": 0}}
    asked = tracker_transport(monkeypatch, body)
    parsed_on: list[int] = []
    real_loads = json.loads

    class Json:
        @staticmethod
        def loads(raw, *a, **k):
            parsed_on.append(threading.get_ident())
            return real_loads(raw, *a, **k)
    monkeypatch.setattr(monitor, "json", Json)

    async def reads():
        loop_thread = threading.get_ident()
        with monitor.shared_tracker_read():
            got = await asyncio.gather(*(monitor.tracker_positions("http://tracker.test", 1.0) for _ in range(3)))
        return loop_thread, got
    loop_thread, got = asyncio.run(reads())
    assert len(asked) == 1, f"{len(asked)} Tracker requests for 3 concurrent read-model reads"
    assert all(reason is None and answer == body for answer, reason in got)
    assert len({id(answer) for answer, _ in got}) == 3, "each caller parses its own copy (callers may change rows)"
    assert len(parsed_on) == 3 and loop_thread not in parsed_on, "the ~170 KB parse ran on the event loop"


def test_reads_outside_the_block_and_after_a_read_ends_ask_the_tracker_again(monkeypatch):
    asked = tracker_transport(monkeypatch, {"items": []})

    async def reads():
        await asyncio.gather(*(monitor.tracker_positions("http://tracker.test", 1.0) for _ in range(3)))
        with monitor.shared_tracker_read():
            await monitor.tracker_positions("http://tracker.test", 1.0)
            await monitor.tracker_positions("http://tracker.test", 1.0)   # nothing is kept after a read ends
    asyncio.run(reads())
    assert len(asked) == 5


def test_a_shared_tracker_failure_reaches_every_joined_reader_as_unreachable(monkeypatch):
    async def handle(self, request):
        await asyncio.sleep(0.01)
        raise httpx.ConnectError("down")
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)

    async def reads():
        with monitor.shared_tracker_read():
            return await asyncio.gather(*(monitor.tracker_positions("http://tracker.test", 1.0) for _ in range(2)))
    assert asyncio.run(reads()) == [(None, "Trade Tracker unreachable (ConnectError)")] * 2


def test_only_the_get_monitor_build_joins_a_tracker_read_never_the_worker_pass(env):  # noqa: F811
    store, tracker = env
    shared: list[bool] = []

    async def spy(url, timeout):
        shared.append(monitor._SHARED_TRACKER_READ.get())
        return await tracker(url, timeout)
    import pytest
    mp = pytest.MonkeyPatch()
    mp.setattr(monitor, "tracker_positions", spy)
    try:
        asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), _no_gate, now=at("10:05"),
                                          bookkeeping=False))
        asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), _no_gate, now=at("10:05"),
                                          bookkeeping=True))
    finally:
        mp.undo()
    assert shared == [True, False]


# ── observed signals: built and encoded off the event loop, same bytes ──────────────────────────────────────────────

def test_observed_signals_build_runs_off_the_loop_and_sends_the_same_bytes(live, monkeypatch):  # noqa: F811
    for i in range(3):
        add(live, f"of00000{i}", side="CE" if i % 2 else "PE")
    feed = Feed(OPEN_AT + timedelta(minutes=10))
    ran_on: dict[str, set[int]] = {"recs": set(), "track": set(), "hit_rate": set()}
    loop_threads: set[int] = set()
    for name in ran_on:
        real = getattr(ob.ObservedSignals, "_recs") if name == "recs" else getattr(ob, name)

        def wrap(*a, _real=real, _name=name, **k):
            ran_on[_name].add(threading.get_ident())
            return _real(*a, **k)
        if name == "recs":
            monkeypatch.setattr(ob.ObservedSignals, "_recs", staticmethod(wrap))
        else:
            monkeypatch.setattr(ob, name, wrap)
    real_fetch = feed.fetch

    async def fetch(symbol):
        loop_threads.add(threading.get_ident())
        return await real_fetch(symbol)
    app = FastAPI()
    router = build_observed_router(live, clock=lambda: feed.now, ltp_fetch=fetch)
    app.include_router(router)
    views: list[dict] = []
    real_view = router.observed_service.view

    async def view(*a, **k):
        views.append(await real_view(*a, **k))
        return views[-1]
    router.observed_service.view = view
    first = run_app(app, "GET", "/api/ideas/observed-signals")
    feed.now += timedelta(minutes=1)
    asyncio.run(router.observed_service.sample_pass(feed.now))   # T-2616: the sample worker's pass, not the read
    second = run_app(app, "GET", "/api/ideas/observed-signals")   # samples exist now: track() runs
    assert first.status_code == second.status_code == 200
    assert loop_threads and all(ran_on.values()), ran_on
    for name, threads in ran_on.items():
        assert not threads & loop_threads, f"{name} ran on the event loop"
    # byte for byte what FastAPI sent for the returned view before (jsonable_encoder + JSONResponse on the loop)
    assert len(views) == 2 and len(views[1]["signals"]) == 3 and any(s["tracking"] for s in views[1]["signals"])
    for response, built in zip((first, second), views):
        assert response.content == JSONResponse(jsonable_encoder(built)).body
