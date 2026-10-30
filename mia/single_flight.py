"""T-1967: THE single-flight rule of every batched quote fetch, shared by market-data (its Kite option-quote and /quotes
REST fetches, insight_data/chain.py) and decisions (its Insight option-quotes batches, orchestrator/ideas/liquidity.py).
Imports no service package.

A reader with names it has no answer for waits only for the fetches in flight that cover one of its names, and starts
exactly ONE new fetch for the names no fetch covers. Before (live 30 Oct 09:55), a reader whose names were not in the
running fetch waited for that fetch and only then sent its own: two waits in a row behind the Kite quote budget, so the
2.0 s option-quotes cap ran out and the strike probe was answered 'pending' (36 of 55 refused sides that morning).
A fetch that has not yet picked its batch (``room`` > 0) still takes later readers' names, up to ``room``, so readers
arriving together share one call."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Iterable


class Flight:
    """One fetch in flight and the names it covers. While ``room`` > 0 (its task has not picked its batch yet) a later
    reader's names join it until it holds ``room``; ``close`` fixes the names it fetches."""
    __slots__ = ("names", "room", "task")

    def __init__(self, names: list[str], room: int):
        self.names, self.room, self.task = list(names), room, None

    def close(self, names: Iterable[str] | None = None) -> list[str]:
        """Fix the batch (default: the names collected so far); no reader joins after this. Returns the names."""
        self.names, self.room = list(self.names if names is None else names), 0
        return self.names


class SingleFlight:
    """The fetches in flight of one kind. ``room`` 0: each fetch covers exactly the names it was started for."""

    def __init__(self, room: int = 0):
        self.room = room
        self._flights: list[Flight] = []

    def running(self) -> list[Flight]:
        """The fetches still running on this event loop (finished ones, or ones bound to another loop, are dropped)."""
        loop = asyncio.get_running_loop()
        self._flights = [f for f in self._flights if not f.task.done() and f.task.get_loop() is loop]
        return self._flights

    def covered(self, but: Flight | None = None) -> set[str]:
        """Every name a running fetch (other than ``but``) covers."""
        return {n for f in self.running() if f is not but for n in f.names}

    def tasks(self) -> list[asyncio.Future]:
        return [f.task for f in self.running()]

    def clear(self) -> None:
        self._flights = []

    def join(self, names: Iterable[str],
             fetch: Callable[[Flight], Awaitable] | None) -> tuple[list[asyncio.Future], list[str]]:
        """(the fetches this reader may wait for, the names left uncovered). Each running fetch that covers one of
        ``names`` is joined (a fetch still collecting takes a name while it has room); for the rest exactly ONE new
        fetch ``fetch(flight)`` is started, with at most ``room`` names (any beyond are returned uncovered: asked on a
        later read). ``fetch`` None (e.g. a backoff holds): nothing is started and the uncovered names are returned."""
        flights = self.running()
        mine: dict[int, Flight] = {}
        left: list[str] = []
        for name in dict.fromkeys(names):
            flight = next((f for f in flights if name in f.names), None) \
                or next((f for f in flights if len(f.names) < f.room), None)
            if flight is None:
                left.append(name)
                continue
            if name not in flight.names:
                flight.names.append(name)
            mine[id(flight)] = flight
        if left and fetch is not None:
            size = self.room or len(left)
            flight, left = Flight(left[:size], self.room), left[size:]
            flight.task = asyncio.ensure_future(fetch(flight))
            flight.task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never an unretrieved exception
            flights.append(flight)
            mine[id(flight)] = flight
        return [f.task for f in mine.values()], left
