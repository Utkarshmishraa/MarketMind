"""T-2042: 'System status source timeout: source http_5xx, timeout s 2, ran s 2.0' still logged in session (decisions,
26 Oct 14:28-15:27), with no 'source late' line after it.

Root cause: a blocking status source ran through asyncio.to_thread, i.e. the loop's DEFAULT executor, which the Desk's
reads share. With that pool busy in session the read waited in its queue, the 2 s budget ran out before it started
(ran_s = the budget, never a late line), and /system showed the 5xx source UNAVAILABLE although the read takes ~15 ms.
Now the status sources run on their own small pool, so a busy default pool cannot starve them.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from orchestrator import system_status as ss


def test_a_busy_default_thread_pool_does_not_time_out_a_status_source(caplog):
    release = threading.Event()
    source = ss.Source("http_5xx", lambda: {"status": ss.OK, "observed_at": None})

    async def run():
        loop = asyncio.get_running_loop()
        busy = ThreadPoolExecutor(max_workers=1)
        loop.set_default_executor(busy)
        blocker = loop.run_in_executor(None, release.wait, 30)    # the Desk's work holds every default thread
        try:
            return await source.read(0.5)
        finally:
            release.set()
            await blocker
    with caplog.at_level(logging.WARNING, logger="orchestrator.system_status"):
        result = asyncio.run(run())
    assert result["status"] == ss.OK                       # old code: UNAVAILABLE "did not answer within 0.5 s"
    assert not [r for r in caplog.records if "system_status_source_timeout" in r.getMessage()]


def test_a_read_that_never_started_says_so(caplog, monkeypatch):
    """The timeout line tells a queued read from a slow one (the 26 Oct line read as a slow query)."""
    hold = threading.Event()
    one = ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(ss, "status_executor", lambda: one)
    first = ss.Source("watchdog", lambda: hold.wait(30) and {"status": ss.OK, "observed_at": None})
    second = ss.Source("http_5xx", lambda: {"status": ss.OK, "observed_at": None})

    async def run():
        task = asyncio.ensure_future(first.read(5.0))
        await asyncio.sleep(0.05)
        out = await second.read(0.2)
        hold.set()
        await task
        return out
    with caplog.at_level(logging.WARNING, logger="orchestrator.system_status"):
        result = asyncio.run(run())
    one.shutdown(wait=True)
    assert result["status"] == ss.UNAVAILABLE
    line = next(r.getMessage() for r in caplog.records if "system_status_source_timeout" in r.getMessage())
    assert "source=http_5xx" in line and "the read had not started" in line
