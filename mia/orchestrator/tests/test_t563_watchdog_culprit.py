"""T-563: the loop watchdog must name the blocking call AFTER the log sinks have cut the record.

9 Oct 2026, 15:00-15:31: 59 event_loop_blocked records, none named the culprit. Both market_observability sinks cut
from the END: sanitize() keeps the first 500 chars of every string field (operational_events) and JsonLineHandler keeps
the first message_max_chars (2000) of the message (journal). The stack was outermost-first, so the uvicorn/middleware
frames filled the kept part. These tests push the blocking call under a deep stack (like a request handler under the
ASGI middleware chain) and read the record back through the real sinks.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import threading
import time

import pytest

DEPTH = 80   # frames above the blocking call (uvicorn + starlette + middleware were about this deep on 9 Oct)


def _run_stalled_loop(sentinel, blocking, holder_target=None):
    from orchestrator import loop_watchdog
    release = threading.Event()

    def nest(n):
        if n == 0:
            blocking()
            return
        nest(n - 1)

    async def main():
        sentinel.start()
        holder = None
        if holder_target is not None:
            holder = threading.Thread(target=holder_target, args=(release,), name="holder", daemon=True)
            holder.start()
        monitor = asyncio.create_task(loop_watchdog.lag_monitor(threshold=0.2, interval=0.05, sentinel=sentinel))
        await asyncio.sleep(0.15)
        nest(DEPTH)
        await asyncio.sleep(0.15)
        monitor.cancel()
        with pytest.raises(asyncio.CancelledError):
            await monitor
        sentinel.stop()
        release.set()
        if holder is not None:
            holder.join(5)

    asyncio.run(main())


def _blocked(caplog):
    records = [r for r in caplog.records if getattr(r, "athena_event", None) == "event_loop_blocked"]
    assert len(records) == 1
    return records[0]


def test_blocking_function_name_survives_the_operations_sanitize_cut(caplog):
    from market_observability.client import sanitize
    from orchestrator import loop_watchdog

    def sqlite_wait_in_request_handler():
        time.sleep(0.8)

    def lock_holder_deep_in_worker(release):
        def inner_writer_holding_lock():
            release.wait(5)

        def level(n):
            if n == 0:
                inner_writer_holding_lock()
            else:
                level(n - 1)
        level(40)

    sentinel = loop_watchdog.StallSentinel(threshold=0.2, check_every=0.05)
    with caplog.at_level(logging.WARNING, logger="orchestrator.loop_watchdog"):
        _run_stalled_loop(sentinel, sqlite_wait_in_request_handler, lock_holder_deep_in_worker)
    record = _blocked(caplog)
    kept = sanitize(record.athena_fields)   # what operational_events stores
    # The old record kept only the outermost 500 chars of the stack: the test really exercises the cut.
    assert "sqlite_wait_in_request_handler" not in kept["stack"]
    assert "sqlite_wait_in_request_handler" in kept["culprit"]
    assert kept["inner_stack_1"].startswith(kept["culprit"])
    # 25 innermost frames, newest first, every chunk under the 500-char field cut.
    chunks = [kept[k] for k in sorted(kept) if k.startswith("inner_stack_")]
    assert all(len(c) <= 500 for c in chunks)
    frames = " < ".join(chunks).split(" < ")
    assert len(frames) == loop_watchdog.INNER_FRAMES
    assert frames[0].endswith("sqlite_wait_in_request_handler") and frames[1].endswith("nest")
    # The holder thread's innermost call site survives too.
    assert "inner_writer_holding_lock" in kept["other_threads"]["holder"]
    assert kept["other_threads"]["holder"].split(" < ")[0].endswith("wait") or \
        "inner_writer_holding_lock" in kept["other_threads"]["holder"][:200]


def test_blocking_function_name_survives_the_journal_message_cap(caplog):
    from market_observability.client import JsonLineHandler
    from market_observability.settings import get as get_setting
    from orchestrator import loop_watchdog

    def sqlite_wait_in_request_handler():
        time.sleep(0.8)

    sentinel = loop_watchdog.StallSentinel(threshold=0.2, check_every=0.05)
    with caplog.at_level(logging.WARNING, logger="orchestrator.loop_watchdog"):
        _run_stalled_loop(sentinel, sqlite_wait_in_request_handler)
    record = _blocked(caplog)
    line = json.loads(JsonLineHandler("orchestrator", stream=io.StringIO()).format(record))
    cap = int(get_setting("logging", "message_max_chars"))
    assert len(record.getMessage()) > cap, "the stack is deep enough that the journal cuts the message"
    head = line["message"][:cap]
    assert "culprit=" in head and "sqlite_wait_in_request_handler" in head.split("\n", 1)[0]
    assert "sqlite_wait_in_request_handler" in line["fields"]["culprit"]


def test_pack_keeps_every_chunk_under_the_field_limit():
    from orchestrator.loop_watchdog import pack
    frames = [f"ideas/service.py:{i} function_number_{i}" for i in range(25)] + ["x" * 900]
    chunks = pack(frames, 480)
    assert all(len(c) <= 480 for c in chunks)
    assert " < ".join(chunks).split(" < ")[:25] == frames[:25]
