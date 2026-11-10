"""Owner 10 Nov 2026 (Slow pages: Ideas and alerts Inbox p95 727 ms, Day review p95 654 ms). Counted builds and fetches on
fixed data; no timing asserts. Each test fails on the old code.

- Inbox: a change hint moved the kept list's version and the NEXT read rebuilt while it waited; position changes (every
  few seconds in session) also rebuilt the history view, which shows no position fact. Now the hint itself starts the
  rebuild in the background (coalesced in a burst) and the history view ignores position changes.
- Day review: every read fetched your trades over HTTP and read the paper ledger again. Now the day's review is kept."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import personal_day_review as pdr
from ideas.http_perf import INBOX_CHANGE_TYPES, inbox_change_types
from ideas.read_flights import ChangePrebuild


class Bus:
    def __init__(self):
        self.listeners = []

    def add_listener(self, fn):
        self.listeners.append(fn)

    def hint(self, type_):
        for fn in self.listeners:
            fn({"type": type_})


def test_a_burst_of_new_card_hints_rebuilds_each_kept_list_behind_the_reads_coalesced():
    async def scenario():
        bus, built = Bus(), []

        async def refresh(query):
            built.append(query)
            await asyncio.sleep(0)
        pre = ChangePrebuild(("new_idea", "inbox_changed"), refresh)
        pre.remember(("live", "history"), bus)
        pre.remember(("live", "list"), bus)
        for _ in range(34):                     # 9 Nov 12:15: 34 ideas in one minute
            bus.hint("new_idea")
        bus.hint("position_changed")            # not a type this prebuild follows
        for _ in range(20):
            await asyncio.sleep(0)
        return built
    built = asyncio.run(scenario())
    assert set(built) == {("live", "history"), ("live", "list")}
    assert len(built) <= 4                      # one pass, at most one more for the hints that came during it


def test_the_history_view_does_not_rebuild_on_a_position_change():
    assert "position_changed" not in inbox_change_types("history")
    assert "position_changed" not in inbox_change_types("events")
    assert inbox_change_types(None) == INBOX_CHANGE_TYPES


def test_the_day_review_is_kept_and_refreshed_behind_the_read():
    fetches, t = [], [0.0]

    async def fetch_today(_url):
        fetches.append(1)
        return {"items": []}, None
    app = FastAPI()
    app.include_router(pdr.build_router(fetch_today=fetch_today, mia_reader=lambda d: ([], "paper ledger", None),
                                        clock=lambda: datetime(2026, 11, 9, 13, 0, tzinfo=timezone.utc),
                                        kept_clock=lambda: t[0]))
    client = TestClient(app)
    a = client.get("/api/ideas/personal/day-review").json()
    b = client.get("/api/ideas/personal/day-review").json()
    assert a == b and len(fetches) == 1         # the second read: memory
    t[0] += pdr.KEEP_SECONDS + 1
    client.get("/api/ideas/personal/day-review")
    assert len(fetches) == 2                    # served at once; one rebuild behind it
    t[0] += pdr.STALE_SECONDS + 1
    client.get("/api/ideas/personal/day-review")
    assert len(fetches) == 3
