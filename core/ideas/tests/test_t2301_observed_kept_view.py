"""T-2301 (perf sweep 30 Oct: observed-signals p95 3.7 s, every over-budget Desk load waited on it; ~0.1 s alone).

Root cause: the built view was kept 2 s, so every 10 s Desk poll rebuilt it on the request path, and a build waits on
other services (the engine's LTP per open symbol in the session; after the time exit a Kite 1m history read per signal
without a stored final outcome, queued on the shared history limiter). Now a view younger than SERVE_STALE_SECONDS is
answered at once while one background build replaces it (read_flights.KeptAnswers).

Injected engine LTP held on an Event (no engine, no Kite, no network, no sleeps); SIMULATED signals."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from ideas import observed_signals as ob
from ideas.tests.test_t333_observed_signals import OPEN_AT, Feed, add, live, service  # noqa: F401


class HeldFeed(Feed):
    def __init__(self, at, ltp):
        super().__init__(at, ltp)
        self.gate: asyncio.Event | None = None

    async def fetch(self, symbol):
        if self.gate is not None:
            await self.gate.wait()
        return await super().fetch(symbol)


def test_t2301_a_poll_inside_the_stale_window_never_waits_for_the_engine(live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ob, "MEMO_SECONDS", 0)               # every read is past the keep window ...
    monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 3600)     # ... and inside the serve-stale one
    add(live, "ce000001")
    feed = HeldFeed(OPEN_AT + timedelta(minutes=5), 100.5)
    svc = service(live, feed)

    async def main():
        await svc.sample_pass(feed.now)                       # T-2616: the sample worker samples, never the read
        first = await svc.view()
        assert first["signals"][0]["tracking"]["price_now"] == 100.5 and feed.calls == ["NIFTY"]
        feed.now, feed.ltp, feed.gate = OPEN_AT + timedelta(minutes=6), 100.8, asyncio.Event()
        held = asyncio.ensure_future(svc.sample_pass(feed.now))
        for _ in range(5):
            await asyncio.sleep(0)                            # the worker's pass reaches the engine call and waits
        second = await asyncio.wait_for(svc.view(), 1.0)      # a read never waits for the engine (holds no lock on it)
        assert second is first and feed.calls == ["NIFTY"]
        await asyncio.gather(*svc._kept.rebuilding.values())
        assert feed.calls == ["NIFTY"]                        # the background build asked the engine nothing either
        feed.gate.set()
        await held
        monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 0)
        third = await svc.view()                              # built from the 10:31 sample
        assert third["signals"][0]["tracking"]["price_now"] == 100.8 and third["as_of"] != first["as_of"]
    asyncio.run(main())


def test_t2301_a_new_ist_day_is_built_while_the_read_waits(live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 3600)
    add(live, "ce000001")
    feed = HeldFeed(OPEN_AT + timedelta(minutes=5), 100.5)
    svc = service(live, feed)

    async def main():
        first = await svc.view()
        feed.now = OPEN_AT + timedelta(days=1)                # the next IST day: yesterday's board is never served
        nxt = await svc.view()
        assert nxt["session"] != first["session"] and not svc._kept.rebuilding
    asyncio.run(main())
