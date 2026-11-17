"""T-3864 (live 17 Nov 2026: market-data's /ticks/latest reads (0.3 s budget) and broker's /bars chart reads (0.25 s) of
this service gave up together at 5-minute closes, 09:20:02, 10:05:02, 10:50:02 ...): the bar-close work of a tick drain or
of the quiet-minute flush ran in one synchronous step on the event loop that also answers every read. Now it runs in
short slices (loop_slice) and a read waiting meanwhile is answered between two ticks / two symbols. Each test fails on
the old code (the read waited for the whole slow close). Capture is unchanged: spool first, same order, ack after the
last tick. SIMULATED ticks and a deliberately slow bar close; no Kite, no network."""
import asyncio
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from collector import loop_slice
from collector.bars import IST
from collector.spool import read_ack, replay_spool
from collector.tests.test_collector import make, run_with, until
from collector.tests.fake_ticker import ist, random_walk
from collector.tests.test_service import at, make_engine

pytestmark = pytest.mark.timing   # T-1709: asserts a wall-clock wait below a bound (one process in the gate)

SLOW_CLOSE_S = 0.02    # one tick's (one symbol's) simulated bar-close work
READ_WAIT_MAX_S = 0.2   # the old code made a read wait the whole close: 30 x 0.02 s = 0.6 s


async def _probe(stop, waits, read):
    """A reader: asks every few ms and records how long each ask waited for the loop."""
    deadline = time.perf_counter() + 10                                  # never hangs a run
    while not stop() and time.perf_counter() < deadline:
        asked = time.perf_counter()
        await asyncio.sleep(0.002)
        read()
        waits.append(time.perf_counter() - asked)


def test_a_read_is_answered_while_a_slow_bar_close_drains(tmp_path):
    c, fake, spool = make(tmp_path)
    walk = random_walk(11, ist(2026, 10, 6, 9, 15), 5)                  # 30 ticks of one stock
    got, waits = [], []

    def slow_sink(t):                                                      # a heavy close per tick (blocks the loop)
        time.sleep(SLOW_CLOSE_S)
        got.append(t)

    async def drive():
        assert await until(lambda: fake.running)
        probe = asyncio.create_task(_probe(lambda: len(got) == len(walk), waits, lambda: c.watch_view([11])))
        await asyncio.sleep(0.01)
        fake.push(walk)                                                    # one Kite packet: the whole close at once
        assert await until(lambda: len(got) == len(walk), timeout=10)
        await probe

    asyncio.run(run_with(c, slow_sink, drive))
    assert max(waits) < READ_WAIT_MAX_S, max(waits)                       # old code: ~0.6 s
    day = datetime.now(IST).date()
    assert [t.ts_exchange for t in got] == [t.ts_exchange for t in replay_spool(tmp_path, day)]   # same order
    assert read_ack(tmp_path, day) == spool.last_seq == len(walk)          # every tick spooled and acked


def test_the_quiet_minute_flush_lets_a_read_in_between_symbols(tmp_path):
    clock = [at(10, 0, 2)]
    eng, _port, _gw = make_engine(tmp_path, clock)
    eng.warmup["state"] = "done"                                           # the closer's gate is open
    flushed = []

    class SlowBuilder:
        def __init__(self, sym):
            self.sym = sym

        def flush(self, now):
            time.sleep(SLOW_CLOSE_S)
            flushed.append(self.sym)
            return []
    eng.runtimes = {f"S{i}": SimpleNamespace(builder=SlowBuilder(f"S{i}"), has_fut=False,
                                             stack=SimpleNamespace(flush=lambda now, grace: {}))
                    for i in range(30)}
    eng._bars_only = lambda: []
    waits = []

    async def go():
        probe = asyncio.create_task(_probe(lambda: len(flushed) == 30, waits, lambda: None))
        await asyncio.sleep(0.01)
        await eng._flush_quiet(clock[0])
        await probe

    asyncio.run(go())
    assert flushed == [f"S{i}" for i in range(30)]                        # every symbol, in order
    assert max(waits) < READ_WAIT_MAX_S, max(waits)                       # old code: ~0.6 s, and not awaitable


def test_short_work_never_pauses_and_long_work_pauses_between_units():
    now = [0.0]
    s = loop_slice.Slicer(slice_s=0.02, clock=lambda: now[0])

    async def steps():
        for _ in range(5):
            now[0] += 0.001
            await s.maybe()
        short = s.pauses
        now[0] += 0.05
        await s.maybe()
        return short, s.pauses
    assert asyncio.run(steps()) == (0, 1)
