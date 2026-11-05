"""T-2683 (live 2 Nov: /api/trades/personal/closed 318 ms against its 300 ms budget; 5 Nov p50 5 ms on a kept answer,
p95 432 ms on a rebuild): each rebuild hydrated EVERY closed leg ever stored, then looked up each leg's events, idea
link and idea match with about four store round trips per leg. Now only the range's legs are hydrated and every leg's
lookups share one connection and a few chunked queries, so the rebuild's store work no longer grows with the legs.

Fails on the old code: 30 legs took 92 store connections (about three per leg); here at most a fixed handful."""
from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager

from trades.tests.test_t977_order_history import DAY, _store_leg, ist, world  # noqa: F401 (fixture)

LEGS = 30
MAX_CONNECTIONS = 6   # the store read, the hydrate, the lookups, the recorded orders (+ slack), independent of LEGS


def _legs(world):  # noqa: F811
    repo, fake, recorder, tracker = world
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    _store_leg(tracker)
    with repo.connect() as conn:
        row = conn.execute("SELECT payload FROM personal_positions WHERE id='iex'").fetchone()
    pos = json.loads(row["payload"])
    for n in range(1, LEGS):
        with repo.connect() as conn:
            tracker._save(conn, {**pos, "id": f"iex-{n}"}, ist("12:08:00"))
    tracker.record_idea_link("iex-3", {"action": "LINK", "idea_id": "idea-42"})
    tracker.record_idea_link("iex-4", {"action": "LINK", "idea_id": "idea-43"})
    tracker.record_idea_link("iex-4", {"action": "UNLINK"})
    with repo.connect() as conn:
        tracker._emit(conn, {**pos, "id": "iex-5"}, "TARGET_1_HIT", "t1", 2.4, ist("11:50:00"), "T1 hit")
    return repo, tracker


def _counting(repo):
    calls = []
    real = repo.connect

    @contextmanager
    def connect():
        calls.append(1)
        with real() as conn:
            yield conn
    repo.connect = connect
    return calls


def test_the_closed_rebuild_uses_a_fixed_number_of_store_connections_whatever_the_legs(world):  # noqa: F811
    repo, tracker = _legs(world)
    calls = _counting(repo)
    body = tracker.closed_trades(DAY, DAY)
    assert len(body["items"]) == LEGS
    assert len(calls) <= MAX_CONNECTIONS, len(calls)


def test_the_batched_lookups_answer_exactly_what_the_per_leg_reads_answer(world):  # noqa: F811
    _, tracker = _legs(world)
    items = {i["id"]: i for i in tracker.closed_trades(DAY, DAY)["items"]}
    assert items["iex-3"]["idea_link"] == {"idea_id": "idea-42", "basis": "USER_LINK", "idea_entry": None}
    assert items["iex-4"]["idea_link"] is None                    # the newest link event is an UNLINK
    assert items["iex-5"]["events"] == ["TARGET_1_HIT"]
    for pid, item in items.items():
        assert item["idea_link"] == tracker.trade_idea(pid)
        assert item["events"] == [e["event_type"] for e in tracker.events_for(pid)]
        assert tracker.closed_trade(pid)["item"] == item          # the per-trade read builds the same leg
