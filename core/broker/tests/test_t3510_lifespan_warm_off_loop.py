"""T-3510 (round 2b review, 13 Nov 2026): the broker's async lifespan called session_controller.warm_inputs() directly
(SWRCache.warm takes the cache lock, then starts a thread), so a held lock blocked the event loop during start-up.
Now the lifespan awaits warm_session_inputs, which runs it in a worker thread. No network, no Kite."""
from __future__ import annotations

import asyncio
import inspect
import threading

from src import app_factory


def test_the_session_warm_runs_off_the_event_loop():
    async def run():
        loop_thread, ran_on = threading.get_ident(), []
        got = await app_factory.warm_session_inputs(lambda: (ran_on.append(threading.get_ident()), True)[1])
        return got, loop_thread, ran_on
    got, loop_thread, ran_on = asyncio.run(run())
    assert got is True and ran_on and ran_on[0] != loop_thread


def test_the_lifespan_awaits_it_instead_of_calling_warm_inputs_inline():
    source = inspect.getsource(app_factory.lifespan)
    assert "await warm_session_inputs(session_controller.warm_inputs)" in source
    assert "session_controller.warm_inputs()" not in source   # old code: called on the loop
