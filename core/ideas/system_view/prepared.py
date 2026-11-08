"""Prepared parts kept in memory: each is built when its data changes, never on a page's request.

A part is one existing read of the System page (the operations board, the nightly jobs, the storage survey...). The
worker checks every part's fingerprint (a few file times and the newest event, cheap) every TICK_S seconds and rebuilds
a part whose fingerprint changed or whose answer is older than its own max age (for a part whose words depend on time).
A request only reads memory; the one exception is a part that was never built (the first read after a start, before
the worker's first pass), which is built once and shared by every read waiting for it.

A failed build keeps the last good answer and says why (status UNAVAILABLE + reason), so the page shows "could not be
read" with the reason, never an empty answer that looks like "nothing there". Read-only: no orders, no credentials.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Hashable

AVAILABLE, UNAVAILABLE, NOT_BUILT = "AVAILABLE", "UNAVAILABLE", "NOT_BUILT"
TICK_S = 5.0
BUILD_TIMEOUT_S = 60.0   # one part's build; past it the part says so and the next pass tries again
SCHEMA = "mm.system_view.v1"


@dataclass
class Part:
    """One prepared read. ``build`` returns the body; ``fingerprint`` is cheap and changes when its data changes."""
    name: str
    build: Callable[[], Awaitable[Any]]
    max_age_s: float
    fingerprint: Callable[[], Hashable] | None = None
    body: Any = None
    status: str = NOT_BUILT
    reason: str = ""
    built_at: float | None = None          # monotonic, of the last attempt that answered
    built_iso: str | None = None
    build_ms: float | None = None
    seen: Hashable = None
    running: asyncio.Future | None = field(default=None, repr=False)

    def answer(self, now: float) -> dict[str, Any]:
        return {"status": self.status, "reason": self.reason or None, "built_at": self.built_iso,
                "age_s": None if self.built_at is None else round(max(0.0, now - self.built_at), 1),
                "build_ms": self.build_ms, "body": self.body}


def _fingerprint(part: Part) -> Hashable:
    if part.fingerprint is None:
        return None
    try:
        return part.fingerprint()
    except Exception as exc:  # noqa: BLE001 - an unreadable fingerprint means "rebuild", never a stop
        return ("unreadable", type(exc).__name__)


class Prepared:
    """The parts and the views made of them. ``clock`` is monotonic; ``wall`` gives the ISO build time."""

    def __init__(self, parts: list[Part], views: dict[str, tuple[str, ...]], *, rebuildable: frozenset[str] = frozenset(),
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.parts = {p.name: p for p in parts}
        self.views = views
        self.rebuildable = rebuildable   # the quick parts an owner's change may ask to build again at once
        self.clock, self.wall = clock, wall
        unknown = {n for names in views.values() for n in names} - set(self.parts)
        if unknown:
            raise ValueError(f"views name unknown parts: {sorted(unknown)}")

    def due(self, part: Part) -> tuple[bool, Hashable]:
        """Whether the part needs a build now, and its current fingerprint."""
        mark = _fingerprint(part)
        if part.built_at is None:
            return True, mark
        return mark != part.seen or self.clock() - part.built_at >= part.max_age_s, mark

    async def build(self, part: Part, mark: Hashable = None) -> None:
        """Builds one part; two callers at once share one build."""
        if part.running is not None:
            await asyncio.shield(part.running)
            return
        part.running = asyncio.get_running_loop().create_future()
        started = self.clock()
        try:
            body = await asyncio.wait_for(part.build(), BUILD_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 - a failed part says so; the last good body stays, labelled
            part.status, part.reason = UNAVAILABLE, f"{type(exc).__name__}: {exc}"[:200]
        else:
            part.body, part.status, part.reason = body, AVAILABLE, ""
        finally:
            part.seen = mark if mark is not None else _fingerprint(part)
            part.built_at = self.clock()
            part.built_iso = self.wall().isoformat()
            part.build_ms = round((part.built_at - started) * 1000, 1)
            running, part.running = part.running, None
            running.set_result(None)

    async def refresh(self) -> list[str]:
        """One worker pass: every due part rebuilt (together); returns the names built."""
        due = []
        for part in self.parts.values():
            needed, mark = self.due(part)
            if needed and part.running is None:
                due.append((part, mark))
        await asyncio.gather(*(self.build(p, m) for p, m in due))
        return [p.name for p, _ in due]

    async def view(self, name: str, rebuild: tuple[str, ...] = ()) -> dict[str, Any]:
        """A view's answer from memory. A never-built part is built once, now; ``rebuild`` names the view's parts the
        owner just changed (a saved switch, a requested restart, a Kite login), built again before the answer."""
        names = self.views[name]
        await asyncio.gather(*(self.build(self.parts[n]) for n in names
                               if self.parts[n].built_at is None or n in rebuild))
        now = self.clock()
        parts = {n: self.parts[n].answer(now) for n in names}
        return {"schema": SCHEMA, "view": name, "served_at": self.wall().isoformat(), "parts": parts}

    async def worker(self, sleep: Callable[[float], Awaitable[None]], beat: Callable[[], None] = lambda: None) -> None:
        while True:
            await self.refresh()
            beat()
            await sleep(TICK_S)
