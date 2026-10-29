"""Identical concurrent reads share one build (T-1963). Its own module, with no clock read, so an engine-path
module (monitor's Tracker read, T-2263) can use it without pulling the HTTP layer into the engine clock seam."""
from __future__ import annotations

import asyncio
from typing import Any


class ReadFlights:
    """T-1963 (live 29 Oct 09:21: Ideas p95 2.1 s, Inbox 2.2 s, Acks 0.66 s while each answers alone in 10-150 ms): a
    Desk page load sends ~30 reads at once, the web server and the browser often ask for the SAME list at the same
    instant, and every one of them rebuilt it. The Orchestrator is one Python process, so 30 builds share one GIL and
    the last answer waits for the sum of all of them. Identical concurrent reads now share ONE build: the first read
    runs it, every read with the same key that arrives while it runs awaits the same result (or the same exception).
    The key must name the store write version, so a read arriving after a write never joins a build from before it.
    The build is shielded: a reader that disconnects never cancels it for the others. Nothing is kept after the build
    ends (caching stays with the caller); one event loop, so the dict needs no lock."""

    def __init__(self) -> None:
        self.inflight: dict[Any, asyncio.Future] = {}
        self.stats = {"builds": 0, "joined": 0}

    async def run(self, key, build):
        """The result of ``await build()`` for ``key``, shared with every concurrent caller of the same key."""
        task = self.inflight.get(key)
        if task is not None:
            self.stats["joined"] += 1
            return await asyncio.shield(task)
        task = asyncio.ensure_future(build())
        self.inflight[key] = task
        self.stats["builds"] += 1

        def _done(t, key=key):
            if self.inflight.get(key) is t:
                del self.inflight[key]
            if not t.cancelled():
                t.exception()   # retrieved: a build nobody awaits any more never logs "exception never retrieved"
        task.add_done_callback(_done)
        return await asyncio.shield(task)
