"""G6 #4 (time-awareness audit, owner 24 Oct 2026): after the F&O close the picks board is evaluated once and kept until
the next IST day. The old worker evaluated every 15 s around the clock; after the close the engine scanner is STALE, so
each pass refreshed up to 15 candidates through /indicators (~3,600 engine reads an hour, 15:15 to midnight)."""
from __future__ import annotations

import asyncio
from datetime import datetime

from orchestrator.ideas.series import IST
from orchestrator.tests.test_picks import SCANNER, make_service


def _counting():
    calls: list[str] = []
    stale = {**SCANNER, "stale": True, "session_open": False}

    async def fetch(path):
        calls.append(path)
        if path.startswith("/scanner"):
            return 200, stale
        return 200, {"price": {"ltp": 99.0, "change_pct": 0.1, "tags": [], "tick_age_s": 1.0}, "tf": {"5m": {}}}
    return fetch, calls


def _passes(service, clock, times) -> None:
    for when in times:
        clock["now"] = when
        service.cached_at = float("-inf")   # the evaluate_seconds TTL is spent: only the quiet rule can reuse
        asyncio.run(service.evaluate())


def test_after_the_close_the_board_is_evaluated_once_per_ist_day(tmp_path):
    fetch, calls = _counting()
    clock = {"now": datetime(2026, 10, 6, 15, 45, tzinfo=IST)}   # Tue, after the 15:40 F&O close
    service, _ = make_service(tmp_path, fetch)
    service.clock = lambda: clock["now"]
    _passes(service, clock, [datetime(2026, 10, 6, 15, 45, tzinfo=IST)])
    first = len(calls)
    assert first >= 1
    # 15:45 -> 23:59 every 15 s: before ~1,900 passes with engine reads each; now none
    _passes(service, clock, [datetime(2026, 10, 6, h, m, tzinfo=IST) for h in range(16, 24) for m in (0, 30)])
    assert len(calls) == first
    _passes(service, clock, [datetime(2026, 10, 7, 0, 5, tzinfo=IST)])   # a new IST day: one evaluation
    assert len(calls) > first
    again = len(calls)
    _passes(service, clock, [datetime(2026, 10, 7, 3, 0, tzinfo=IST)])
    assert len(calls) == again


def test_in_session_every_pass_still_reads_the_engine(tmp_path):
    fetch, calls = _counting()
    clock = {"now": datetime(2026, 10, 6, 11, 0, tzinfo=IST)}
    service, _ = make_service(tmp_path, fetch)
    service.clock = lambda: clock["now"]
    _passes(service, clock, [datetime(2026, 10, 6, 11, 0, tzinfo=IST)])
    first = len(calls)
    _passes(service, clock, [datetime(2026, 10, 6, 11, 1, tzinfo=IST)])
    assert len(calls) > first


def test_a_read_after_the_close_reuses_the_workers_board(tmp_path):
    fetch, calls = _counting()
    clock = {"now": datetime(2026, 10, 6, 16, 0, tzinfo=IST)}
    service, _ = make_service(tmp_path, fetch)
    service.clock = lambda: clock["now"]
    _passes(service, clock, [clock["now"]])
    first = len(calls)
    clock["now"] = datetime(2026, 10, 6, 21, 0, tzinfo=IST)
    service.cached_at = float("-inf")
    view = asyncio.run(service.view())
    assert view is service.cached and len(calls) == first
