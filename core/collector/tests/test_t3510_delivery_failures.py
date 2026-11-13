"""T-3510 (round 2b review, 13 Nov 2026): the collector's signal deliveries and contract-bar writes ran as tasks whose
only done-callback dropped them from the held set, so a delivery that raised vanished (asyncio's "exception never
retrieved" at best). Now each is held through _track_delivery: a failure is counted (health consumer_errors.delivery)
and logged as delivery_task_failed; a cancelled task (shutdown) is not a failure. Capture is not touched. SIMULATED
engine (FakeTicker, FakeGateway); no Kite, no network."""
from __future__ import annotations

import asyncio
import logging

from collector.tests.test_service import at, make_engine


def test_a_delivery_that_raised_is_counted_and_logged(tmp_path, caplog):
    eng, _port, _gw = make_engine(tmp_path, [at(10, 0, 5)])

    async def boom():
        raise RuntimeError("SIMULATED gateway bug")

    async def held():
        await asyncio.Event().wait()

    async def run():
        loop = asyncio.get_running_loop()
        failed, ok, cancelled = loop.create_task(boom()), loop.create_task(asyncio.sleep(0)), loop.create_task(held())
        for task, what in ((failed, "signal"), (ok, "research_signal"), (cancelled, "contract_bars")):
            eng._track_delivery(task, what)
        assert len(eng.delivery_tasks) == 3
        cancelled.cancel()
        await asyncio.gather(failed, ok, cancelled, return_exceptions=True)
        await asyncio.sleep(0)                      # scheduling only: the done-callbacks run
    with caplog.at_level(logging.ERROR):
        asyncio.run(run())
    assert eng.delivery_tasks == set() and eng.delivery_failures == 1   # old code: no count, nothing logged
    events = [r for r in caplog.records if getattr(r, "log_event", None) == "delivery_task_failed"]
    assert len(events) == 1 and events[0].log_fields == {"what": "signal", "error": "RuntimeError", "count": 1}
