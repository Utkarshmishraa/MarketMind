"""Live 2 Nov 2026: the ideas loop stopped for 0.3-0.85 s every 30-90 s (perf probe 10:21, 11:21, 13:22 IST; a 2 s poll
13:42-13:47 IST) while each handler took ~1.4 ms, and nothing named the cause: the stack sentinel fires only over 2 s
and cannot run while the GIL is held. Each test fails on the old code (no garbage-collection timer, no gc block in
/api/ideas/status, no count of late wake-ups with a long collection inside). Injected clocks, no elapsed-time checks."""
import asyncio
import gc

from ideas import loop_watchdog


class _Clock:
    def __init__(self, values):
        self.values = list(values)

    def __call__(self):
        return self.values.pop(0)


def test_every_collection_is_timed_once_installed():
    pauses = loop_watchdog.GcPauses()
    loop_watchdog.install_gc_pauses(pauses)
    loop_watchdog.install_gc_pauses(pauses)   # once per process, never twice
    try:
        assert gc.callbacks.count(pauses.callback) == 1
        gc.collect()
        assert pauses.snapshot()["collections"]["gen2"] >= 1
    finally:
        gc.callbacks.remove(pauses.callback)


def test_a_long_collection_is_counted_and_found_inside_a_late_wake_up():
    pauses = loop_watchdog.GcPauses(clock=_Clock([10.0, 10.8, 20.0, 20.01]))
    pauses.callback("start", {"generation": 2})
    pauses.callback("stop", {"generation": 2})     # 800 ms full collection, ended at 10.8
    pauses.callback("start", {"generation": 0})
    pauses.callback("stop", {"generation": 0})     # 10 ms young collection: not a pause
    snap = pauses.snapshot()
    assert snap["max_ms"]["gen2"] == 800 and snap["over_100ms"]["gen2"] == 1 and snap["over_500ms"] == 1
    assert snap["over_100ms"]["gen0"] == 0
    assert pauses.paused_ms(10.0, 11.0) == 800
    assert pauses.paused_ms(11.0, 30.0) == 0


def test_lag_monitor_counts_late_wake_ups_with_a_long_collection_inside():
    class _Pauses:
        def paused_ms(self, start, end):
            return 700

    counter = loop_watchdog.LagCounter()
    # one wake-up 0.8 s late (interval 0.5: started 0.0, woke 1.3), then the test stops the monitor
    clock = _Clock([0.0, 1.3, 1.3])

    async def run():
        task = asyncio.ensure_future(loop_watchdog.lag_monitor(threshold=5.0, interval=0, clock=clock,
                                                               counter=counter, pauses=_Pauses()))
        while counter.samples < 1:
            await asyncio.sleep(0)
        task.cancel()
    asyncio.run(run())
    snap = counter.snapshot()
    assert snap["lag_over_500ms"] == 1 and snap["lag_over_500ms_with_gc"] == 1


def test_status_block_carries_the_gc_pauses():
    assert set(loop_watchdog.stats()["gc"]) >= {"collections", "max_ms", "over_100ms", "over_500ms"}
