"""Identical concurrent reads share one build (T-1963). Its own module, with no clock read, so an engine-path
module (monitor's Tracker read, T-2263) can use it without pulling the HTTP layer into the engine clock seam."""
from __future__ import annotations

import asyncio
import os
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


class LastGood:
    """T-4077: one upstream read that a refresh waits on for at most a short budget. The read runs as ONE task (a
    caller arriving while it runs joins it); a read that answers inside the budget is the answer, exactly as before (a
    failure included). A read that does not keeps running in the background, and the caller gets the last good answer
    with when it was read, or None when there is none yet (the caller then says so; it never shows an empty answer as
    fact). A good answer (``good(answer)``) replaces the kept one whenever its read ends, waited for or not. ``wall`` is
    the caller's clock seam (this module reads no clock); one event loop, so no lock."""

    def __init__(self, wall, good=lambda answer: answer is not None) -> None:
        self.wall, self.good = wall, good
        self.kept: tuple[Any, Any] | None = None   # (answer, read at)
        self.task: asyncio.Future | None = None
        self.stats = {"fresh": 0, "last_good": 0, "none": 0}

    def reset(self) -> None:
        self.kept, self.task = None, None

    def _start(self, fetch) -> asyncio.Future:
        if (self.task is not None and not self.task.done()
                and self.task.get_loop() is asyncio.get_running_loop()):   # a read of an ended loop (tests) is gone
            return self.task

        async def run():
            answer = await fetch()
            if self.good(answer):
                self.kept = (answer, self.wall())
            return answer
        task = self.task = asyncio.ensure_future(run())

        def _done(t):
            if not t.cancelled():
                t.exception()   # retrieved: a read nobody waits for never logs "exception never retrieved"
        task.add_done_callback(_done)
        return task

    async def read(self, fetch, budget_s: float) -> tuple[str, Any, Any]:
        """("fresh", answer, None) when the read answered within ``budget_s``; else ("last_good", answer, read at) or
        ("none", None, None) while the read goes on behind."""
        task = self._start(fetch)
        if not task.done():
            await asyncio.wait({task}, timeout=max(0.0, budget_s))   # never cancels the read: it goes on behind
        if task.done():
            self.stats["fresh"] += 1
            return "fresh", task.result(), None
        if self.kept is not None:
            self.stats["last_good"] += 1
            return "last_good", self.kept[0], self.kept[1]
        self.stats["none"] += 1
        return "none", None, None


def file_stamp(*paths) -> tuple:
    """(size, mtime_ns) per file, None for a missing one: the ``hard`` version of an answer built from files."""
    out = []
    for p in paths:
        try:
            st = os.stat(p)
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


def sqlite_stamp(path) -> tuple:
    """``file_stamp`` of a WAL database and its -wal file: a commit that is still only in the -wal (another
    container's writer, not checkpointed) moves it too, although the main file is unchanged."""
    return file_stamp(path, f"{os.fspath(path)}-wal")


def _seconds(value) -> float:
    return value() if callable(value) else value


class KeptAnswers:
    """One kept answer per query, served without waiting while a newer one is built behind it (T-2279, made shared).

    Root cause it fixes (perf probe 26-30 Oct: Ideas, Inbox, Session outcomes, Risk day, Nifty context over 500 ms in
    the session while each answers alone in 10-150 ms): a read's kept answer was keyed on a version that moves for
    writes the read does not depend on (the decisions database's size and mtime move on EVERY commit: scans, monitor
    state, after-close jobs; the change-bus sequence moves on every monitor rebuild and decision cycle), or
    an upstream read had no kept answer at all, so nearly every read rebuilt or waited on another service, and those
    builds queued behind each other on the one process's GIL (the small reads of a page load waited behind them).

    A read names its version in two parts:
    * ``hard``: what must match for the kept answer to be shown at all (e.g. the change-bus sequence of the change
      types the read depends on, the IST date): a change here is always built while the read waits, so a read a change
      hint triggered never shows the answer from before that change;
    * ``soft``: what may move without the read waiting (e.g. the database file's size and mtime: an unannounced write;
      or nothing, for an answer that only ages): inside ``keep_seconds`` on the same soft version the kept answer IS
      the answer; inside ``stale_seconds`` it is served at once and ONE background build per query replaces it.
    Older or missing answers are built while the read waits. Identical concurrent builds are shared (ReadFlights); an
    answer is only replaced by one whose build started later; a failed background build keeps the served answer and
    calls ``on_error`` (the next read tries again). ``clock`` is the caller's monotonic seam (tests pin it), so this
    module still reads no clock; the two windows are seconds or zero-argument callables (read on every read, so the
    caller's module constant stays the one value)."""

    def __init__(self, clock, keep_seconds: float, stale_seconds: float, max_queries: int = 16,
                 on_error=None, rank=None, keepable=None) -> None:
        self.clock, self.keep_seconds, self.stale_seconds = clock, keep_seconds, stale_seconds
        # T-2422: an answer built from a failed input is that read's answer only (never served again from here)
        self.keepable = keepable
        self.max_queries, self.on_error = max_queries, on_error
        self.rank = rank   # over max_queries the lowest-ranked query is dropped (default: the oldest kept)
        self.kept: dict[Any, tuple[float, Any, Any, Any]] = {}   # query -> (build start, hard, soft, answer)
        self.flights = ReadFlights()
        self.rebuilding: dict[Any, asyncio.Task] = {}          # at most one background build per query
        self.stats = {"kept": 0, "stale": 0, "built": 0}

    def reset(self) -> None:
        """Forget every kept answer and build (a process-wide instance between unit tests: their loops end)."""
        self.kept.clear()
        self.rebuilding.clear()
        self.flights.inflight.clear()

    def peek(self, query, hard, soft) -> tuple[str, Any] | None:
        """("kept" | "stale", answer) when the kept answer for ``query`` may be served now, else None."""
        hit = self.kept.get(query)
        if hit is None or hit[1] != hard:
            return None
        age = self.clock() - hit[0]
        if hit[2] == soft and age < _seconds(self.keep_seconds):
            return "kept", hit[3]
        if age < _seconds(self.stale_seconds):
            return "stale", hit[3]
        return None

    def seed(self, query, hard, soft, answer) -> None:
        """Keep ``answer`` as if built now (DB audit 17 Nov 2026: an answer of this same code build read back from disk
        on its exact inputs, ideas.kept_on_disk), unless the query holds an answer already."""
        if query not in self.kept and (self.keepable is None or self.keepable(answer)):
            self.kept[query] = (self.clock(), hard, soft, answer)
            while len(self.kept) > self.max_queries:
                self.kept.pop(min(self.kept, key=self.rank) if self.rank else next(iter(self.kept)))

    async def build(self, query, hard, soft, build):
        """``await build()`` for (query, hard, soft), shared with identical concurrent builds; kept unless an answer
        whose build started later is kept already."""
        async def run():
            started = self.clock()
            answer = await build()
            if self.keepable is not None and not self.keepable(answer):
                return answer
            newer = self.kept.get(query)
            if newer is None or newer[0] <= started:
                self.kept.pop(query, None)
                self.kept[query] = (started, hard, soft, answer)
                while len(self.kept) > self.max_queries:
                    self.kept.pop(min(self.kept, key=self.rank) if self.rank else next(iter(self.kept)))
            return answer
        return await self.flights.run((query, hard, soft), run)

    def rebuild_behind(self, query, hard, soft, build) -> None:
        """The background build that replaces an answer served stale (one per query at a time)."""
        if query in self.rebuilding:
            return

        async def run() -> None:
            try:
                await self.build(query, hard, soft, build)
            except Exception as exc:   # noqa: BLE001 - reported through on_error; the served answer stays
                if self.on_error is not None:
                    self.on_error(exc)
            finally:
                self.rebuilding.pop(query, None)
        self.rebuilding[query] = asyncio.ensure_future(run())

    async def read(self, query, hard, soft, build) -> tuple[str, Any]:
        """(how, answer): "kept" (no build), "stale" (served now; one background build started) or "built"."""
        hit = self.peek(query, hard, soft)
        if hit is not None:
            how, answer = hit
            self.stats[how] += 1
            if how == "stale":
                self.rebuild_behind(query, hard, soft, build)
            return how, answer
        self.stats["built"] += 1
        return "built", await self.build(query, hard, soft, build)


class ChangePrebuild:
    """Owner 10 Nov 2026 (Slow pages: Ideas and alerts Inbox p95 727 ms, web reads 836 ms): a kept answer whose change
    type moved was rebuilt while the NEXT read waited (KeptAnswers' hard version), so in session nearly every page read
    after an idea arrived paid a whole build. Now the change hint itself starts the rebuild of every query read lately,
    in the background, so the next read finds it kept. A burst of hints (34 ideas in one minute) coalesces: one rebuild
    per query is in flight and at most one more follows it. ``refresh(query)`` builds and keeps that query's answer."""

    def __init__(self, types, refresh, max_queries: int = 16, on_error=None) -> None:
        self.types, self.refresh, self.max_queries, self.on_error = frozenset(types), refresh, max_queries, on_error
        self.queries: dict[Any, None] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.task: asyncio.Task | None = None
        self.dirty = False
        self.rebuilds = 0

    def remember(self, query, bus=None) -> None:
        """A read of ``query`` (the newest last); the first read attaches the hint listener on its loop."""
        self.queries.pop(query, None)
        self.queries[query] = None
        while len(self.queries) > self.max_queries:
            self.queries.pop(next(iter(self.queries)))
        if self.loop is None and bus is not None and callable(getattr(bus, "add_listener", None)):
            self.loop = asyncio.get_running_loop()
            bus.add_listener(self.on_change)

    def on_change(self, body) -> None:
        """The bus's in-process hook (the writer's thread)."""
        if self.loop is not None and isinstance(body, dict) and body.get("type") in self.types:
            self.loop.call_soon_threadsafe(self._kick)

    def _kick(self) -> None:
        if self.task is not None and not self.task.done():
            self.dirty = True
            return
        self.task = asyncio.ensure_future(self._run())

    async def _run(self) -> None:
        while True:
            self.dirty = False
            for query in list(self.queries):
                try:
                    await self.refresh(query)
                    self.rebuilds += 1
                except Exception as exc:  # noqa: BLE001 - the next read builds it; reported
                    if self.on_error is not None:
                        self.on_error(exc)
            if not self.dirty:
                return
