"""T-2067 / architecture review 26 Oct Part 4 #1-#4: the capture path keeps capturing whatever the consumers do.

#4 restart replay: a mid-session restart replayed the whole day's spool synchronously on the event loop (26 Oct 14:13:
3.95 M ticks, 27 s with no drain and no HTTP answer, signals 7-8 min late) and a full queue dropped ticks before disk.
"""
import asyncio
import time
from datetime import date, datetime, timedelta, timezone

from signal_engine.spool import SpoolWriter, read_ack, replay_spool
from signal_engine.types import Tick

from .fake_ticker import ist, kite_tick
from .test_collector import make

UTC = timezone.utc
DAY = date(2026, 10, 6)
RECORDED = 300_000            # a synchronous replay of this many ticks blocks the loop for seconds (26 Oct: 4 M, 27 s)


def _record(root, n):
    base = ist(2026, 10, 6, 9, 15)
    w = SpoolWriter(root, fsync_every_s=3600)
    for k in range(0, n, 50_000):
        chunk = []
        for i in range(k, min(n, k + 50_000)):
            ts = (base + timedelta(microseconds=40_000 * i)).astimezone(UTC)
            chunk.append(Tick(11, "AAA", ts, ts, 100.0 + (i % 50) * 0.05, i + 1, None, None))
        w.append_many(chunk)
    return w


async def _wait(pred, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.01)
    return False


def test_t2067_restart_replay_of_a_large_spool_keeps_the_loop_free_and_loses_no_tick(tmp_path):
    w = _record(tmp_path, RECORDED)
    w.close()
    live_at = ist(2026, 10, 6, 13, 40).timestamp()                  # the restart: live ticks spool into the same day
    c, fake, spool = make(tmp_path, clock=lambda: live_at)
    held, got, lags = [], [], []

    async def drive():
        loop = asyncio.get_running_loop()
        stop = asyncio.Event()

        async def probe():
            while not stop.is_set():
                t0 = loop.time()
                await asyncio.sleep(0.005)
                lags.append(loop.time() - t0 - 0.005)

        c.hold(held.append)
        runner = asyncio.create_task(c.run(got.append))
        prober = asyncio.create_task(probe())
        assert await _wait(lambda: fake.running)
        rec = asyncio.create_task(c.recover(got.append, DAY, 0))
        volume = RECORDED
        for k in range(20):                                         # live ticks while the replay runs
            volume += 1
            fake.push([kite_tick(11, ist(2026, 10, 6, 13, 40, k), 101.0, volume)])
            await asyncio.sleep(0.01)
        replayed = await rec
        assert not c.held
        for k in range(20, 30):                                     # and after it
            volume += 1
            fake.push([kite_tick(11, ist(2026, 10, 6, 13, 40, k), 101.0, volume)])
        assert await _wait(lambda: len(got) == RECORDED + 30), len(got)
        stop.set()
        c.stop()
        await asyncio.wait_for(runner, 5)
        await prober
        return replayed

    replayed = asyncio.run(drive())
    assert replayed >= RECORDED                                     # the recorded day, plus live ticks held meanwhile
    assert [t.volume_cum for t in got] == list(range(1, RECORDED + 31))   # every tick once, in spool order
    assert held and all(t.volume_cum > RECORDED for t in held)      # held live ticks reached the bars via the replay
    assert c.dropped == 0 and read_ack(tmp_path, DAY) == RECORDED + 30
    assert max(lags) < 1.0, max(lags)                               # tick intake and HTTP never stall


def test_t2067_recover_resumes_after_the_checkpoint(tmp_path):
    w = _record(tmp_path, 1000)
    w.ack(940, DAY)                                                 # the previous process applied 940 ticks
    w.close()
    c, _fake, _spool = make(tmp_path)
    got = []
    assert c.checkpoint(DAY) == 940
    assert asyncio.run(c.recover(got.append, DAY, c.checkpoint(DAY))) == 60
    assert [t.volume_cum for t in got] == list(range(941, 1001))
    assert read_ack(tmp_path, DAY) == 1000


def test_t2067_held_ticks_are_spooled_but_never_acked(tmp_path):
    c, fake, spool = make(tmp_path)
    held, sunk = [], []
    c.hold(held.append)

    async def drive():
        task = asyncio.create_task(c.run(sunk.append))
        assert await _wait(lambda: fake.running)
        fake.push([kite_tick(11, ist(2026, 10, 6, 9, 15, 1), 100.0, 1)])
        assert await _wait(lambda: held)
        c.stop()
        await asyncio.wait_for(task, 5)

    asyncio.run(drive())
    day = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    assert sunk == [] and len(held) == 1 and len(list(replay_spool(tmp_path, day))) == 1
    assert read_ack(tmp_path, day) == 0 and c.acked_seq == 0
