"""T-2097 / T-1974 / review (live 29 Oct in session: picks p95 2.4 s, desk/watch p95 2.4-2.9 s, idea review p50 2.3 s).

1. Picks: the worker's board turns stale exactly when its next evaluation starts (it sleeps evaluate_seconds after
   each one), so a read during that evaluation waited for the lock and then ran a second full evaluation (twice the
   engine reads). A running evaluation now answers the read. Its /indicators lookups ran one after another; they now
   run together, with the same symbols asked and the same board built.
2. Desk watch: every read with a side shown built a Contract for each of the ~85,000 NFO catalogue rows on the event
   loop to keep the NIFTY ones; they are built once per catalogue list.
3. Idea review: the same review asked for twice at once made two Kite history reads (each queued on the shared
   history limiter); it is now built once, and the stored idea is read off the event loop.
SIMULATED fixtures only: no Kite, no network, no orders; counts and in-flight peaks, never elapsed time."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

from orchestrator import desk_watch_router
from orchestrator.ideas.series import Bar
from orchestrator.tests.test_picks import SCAN, SCANNER, at, make_service, scan_row
from orchestrator.tests.test_t2247_slow_reads import CLOSED, OPENED, closed_idea
from orchestrator.tests.test_t566_inbox_diet import client  # noqa: F401  (fixture)


# ------------------------------------------------------------------------------------------------ 1. picks
def test_a_picks_read_during_the_workers_evaluation_is_answered_by_it_not_by_a_second_one(tmp_path):
    scans: list[int] = []
    gate: dict = {}

    async def fetch(path):
        if path == "/scanner":
            scans.append(1)
            if len(scans) == 1:
                await gate["open"].wait()      # the worker's evaluation is in flight
            return 200, SCANNER
        return None

    service, _ = make_service(tmp_path, fetch)

    async def run():
        gate["open"] = asyncio.Event()
        worker = asyncio.ensure_future(service.evaluate())      # the worker's pass (saves the board)
        while not scans:
            await asyncio.sleep(0)
        read = asyncio.ensure_future(service.view())            # a GET /picks arriving meanwhile
        for _ in range(5):
            await asyncio.sleep(0)
        gate["open"].set()
        return await worker, await read

    board, served = asyncio.run(run())
    assert served is board, "the read serves the board the running evaluation stored"
    assert len(scans) == 1, "old code: the read waited for the worker, then evaluated again (2 scanner reads)"


def _lookup_service(tmp_path, serial: bool):
    symbols = ("AAA", "BBB", "CCC", "DDD")
    stale = {**SCANNER, "stale": True, "rising": [], "falling": []}   # a stale scanner refreshes every candidate
    state = {"inflight": 0, "peak": 0, "asked": []}
    lock = asyncio.Lock() if serial else None

    async def answer(path):
        state["inflight"] += 1
        state["peak"] = max(state["peak"], state["inflight"])
        await asyncio.sleep(0)                                      # a yield: the round trip
        state["inflight"] -= 1
        symbol = path.rsplit("/", 1)[1]
        state["asked"].append(symbol)
        n = symbols.index(symbol)
        return 200, {"instrument_token": 10 + n, "price": {"ltp": 99.0 + n / 10, "change_pct": 1.0, "tags": [],
                                                            "tick_age_s": 2.0}, "tf": {"5m": {"close": 99.0 + n / 10}}}

    async def fetch(path):
        if path == "/scanner":
            return 200, stale
        if lock is None:
            return await answer(path)
        async with lock:                                            # the old one-after-another order
            return await answer(path)

    service, live = make_service(tmp_path, fetch)
    live.save_scan(dict(SCAN, scan_id="s4", created_at="2026-10-05T13:00:00+00:00",
                        buy=[scan_row(s) for s in symbols], sell=[]))
    return service, state


def test_picks_indicator_lookups_run_together_and_build_the_same_board(tmp_path):
    together, seen = _lookup_service(tmp_path / "a", serial=False)
    one_by_one, reference = _lookup_service(tmp_path / "b", serial=True)
    board = asyncio.run(together.evaluate(force=True))
    expected = asyncio.run(one_by_one.evaluate(force=True))
    assert reference["peak"] == 1
    assert seen["peak"] == 4, "old code: one /indicators read at a time (peak 1)"
    assert sorted(seen["asked"]) == sorted(reference["asked"]) == ["AAA", "BBB", "CCC", "DDD"]
    assert json.dumps(board) == json.dumps(expected), "the same board, byte for byte"
    assert {r["symbol"]: r["ltp"] for r in board["picks"] + board["more"]}["DDD"] == 99.3


# ------------------------------------------------------------------------------------------------ 2. desk watch
def _catalogue(n_underlyings=30):
    rows, token = [], 1
    for root in ["NIFTY", "BANKNIFTY"] + [f"S{i}" for i in range(n_underlyings)]:
        for expiry in ("2026-11-03", "2026-11-24"):
            for k in range(1, 21):
                for side in ("CE", "PE"):
                    rows.append({"exchange": "NFO", "underlying": root, "symbol": f"{root}{expiry}{k}{side}",
                                 "instrument_token": token, "expiry": expiry, "strike": 100.0 * k,
                                 "option_type": side, "lot_size": 75})
                    token += 1
    rows.append({"exchange": "NSE", "underlying": "NIFTY 50", "symbol": "NIFTY 50", "instrument_token": 0})
    return rows


def test_the_watch_builds_the_nifty_contracts_once_per_catalogue_list(monkeypatch):
    built: list[int] = []
    real = desk_watch_router._contracts_from
    monkeypatch.setattr(desk_watch_router, "_contracts_from", lambda rows: built.append(1) or real(rows))
    monkeypatch.setattr(desk_watch_router, "_NIFTY_CONTRACTS", None)
    rows = _catalogue()
    first = desk_watch_router._nifty_contracts(rows)
    for _ in range(5):                                              # five watch reads of the same day's list
        assert desk_watch_router._nifty_contracts(rows) is first
    assert len(built) == 1, "old code: every watch read built a Contract for every NFO row"
    assert first == real(rows).get("NIFTY", []) and len(first) == 80 and {c.underlying for c in first} == {"NIFTY"}
    reloaded = _catalogue()                                         # the hourly / daily reload is a new list
    assert desk_watch_router._nifty_contracts(reloaded) == first and len(built) == 2
    assert desk_watch_router._nifty_contracts(None) == []


def test_the_watch_route_reads_its_contracts_through_the_kept_list():
    import inspect
    src = inspect.getsource(desk_watch_router.build_router)
    assert "_nifty_contracts(rows)" in src and "_contracts_from(rows)" not in src


# ------------------------------------------------------------------------------------------------ 3. idea review
def test_two_identical_review_reads_at_once_make_one_history_read(client):  # noqa: F811
    import httpx

    c, store = client
    # Built from the real date, the idea opened after its fixture contract expired (from 28 Oct 2026), no history read
    # was made and the wait below spun forever, hanging the release gate (31 Oct). Fixed sessions keep it the same on any
    # day; the bounded wait turns a changed read path into a failure, never a hang.
    closed_idea(store, OPENED, CLOSED)
    asked: list[int] = []
    gate: dict = {}

    async def history(token, interval, start, end, *a, **k):
        asked.append(1)
        await gate["open"].wait()
        return [Bar(ts=start + timedelta(minutes=5 * i), open=5, high=5.2, low=4.1, close=5, volume=1) for i in range(3)]
    c.app.state.ideas_service._history = history

    async def run():
        gate["open"] = asyncio.Event()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=c.app), base_url="http://test") as ac:
            reads = [asyncio.ensure_future(ac.get("/api/orchestrator/ideas/REV/review")) for _ in range(2)]
            async def first_history_read():
                while not asked:
                    await asyncio.sleep(0.01)
            try:
                await asyncio.wait_for(first_history_read(), timeout=10)
            except asyncio.TimeoutError:
                gate["open"].set()
                raise AssertionError("the review never asked for history (the read path changed)") from None
            for _ in range(20):
                await asyncio.sleep(0)
            gate["open"].set()
            return await asyncio.gather(*reads)

    first, second = asyncio.run(run())
    assert first.status_code == second.status_code == 200, first.text
    assert first.content == second.content and first.json()["idea_id"] == "REV"
    assert len(asked) == 1, "old code: each concurrent read made its own history read"


def test_the_review_reads_the_stored_idea_off_the_event_loop():
    import inspect

    from orchestrator.ideas.router import idea_review
    src = inspect.getsource(idea_review)
    assert "await asyncio.to_thread(find_idea, store_for(mode), idea_id)" in src
