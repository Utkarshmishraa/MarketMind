"""T-3864 review (17 Nov 2026): what may change while a sliced drain or flush pauses for the loop. The capture rules hold
across a pause: a hold that starts takes the rest of the batch and the drain writes no ack; a hold the drain started under
stays its path while recover ends it; a cancel feeds the rest and acks before it ends the run; a flush stops when warm-up
moves to the spool replay; a read is answered in time while both run. SIMULATED ticks, slow sinks and builders; no Kite,
no network."""
import asyncio
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from collector import bars, service
from collector.bars import IST
from collector.spool import read_ack
from collector.tests.fake_ticker import ist, kite_tick, random_walk
from collector.tests.test_collector import make
from collector.tests.test_service import at, make_engine
from collector.tests.test_t1176_bars_route import body, make as make_bars_engine, tick as bars_tick
from collector.types import Tick
from shared.observability.service_token import service_headers
from shared.observability.tests.at_rest import at_rest   # T-4049: a wall-clock bound is judged with the machine at rest

pytestmark = pytest.mark.timing   # T-1709: tests 6 asserts a wall-clock read time below a bound

SLOW_S = 0.02                     # one tick's / one symbol's simulated bar-close work (one loop slice)
UTC = timezone.utc


def _walk():
    return random_walk(11, ist(2026, 10, 6, 9, 15), 5)                  # 30 ticks of one stock


def _slow(into):
    def sink(t):
        time.sleep(SLOW_S)
        into.append(t)
    return sink


# 1 ------------------------------------------------------------------------------------------------------------------
def test_a_paused_flush_stops_when_warm_up_moves_to_the_spool_replay(tmp_path):
    clock = [at(11, 2, 5)]
    eng, _port, _gw = make_engine(tmp_path, clock)
    eng.warmup["state"] = "backfilling today"
    minute = at(10, 47)
    replayed = bars.BarBuilder("LAST", eng.cfg.sessions.close_grace_seconds)
    closed = []

    def replay_tick(ts, ltp):
        t = ts.astimezone(UTC)
        return Tick(token=29, symbol="LAST", ts_exchange=t, ts_recv=t, ltp=ltp, volume_cum=None, ltq=None, prev_close=None)

    class Slow:
        def __init__(self, i):
            self.i = i

        def flush(self, now):
            time.sleep(SLOW_S)
            if self.i == 5:     # meanwhile start_session finishes its back-fill and the replay feeds an old 10:47 tick
                eng.warmup["state"] = "replaying spool"
                replayed.on_tick(replay_tick(minute + timedelta(seconds=10), 100.0))
            return []
    rts = {f"S{i}": SimpleNamespace(builder=Slow(i), has_fut=False, stack=SimpleNamespace(flush=lambda now, grace: {}))
           for i in range(29)}
    rts["LAST"] = SimpleNamespace(builder=replayed, has_fut=False, stack=SimpleNamespace(flush=lambda now, grace: {}))
    eng.runtimes = rts
    eng._bars_only = lambda: []
    eng._on_1m = lambda rt, bar: closed.append(bar)
    asyncio.run(eng._flush_quiet(clock[0]))
    replayed.on_tick(replay_tick(minute + timedelta(seconds=40), 100.5))   # the replay's next 10:47 tick
    assert closed == [] and replayed.open_minute == minute.astimezone(IST)   # old head: closed by wall time
    assert replayed.late_ticks == 0                                        # old head: 1 (its volume moved on)


# 2 ------------------------------------------------------------------------------------------------------------------
def test_recover_ending_the_hold_during_a_paused_drain_feeds_each_tick_once(tmp_path):
    c, _port, spool = make(tmp_path)
    held, live = [], []
    c.hold(_slow(held))
    acks = []
    real_ack = spool.ack
    spool.ack = lambda seq, *a: (acks.append(seq), real_ack(seq, *a))[1]
    walk = _walk()
    day = datetime.now(IST).date()

    async def go():
        c._on_tick(walk)
        drain = asyncio.create_task(c._drain(lambda t: pytest.fail("held ticks never reach the sink")))
        await asyncio.sleep(SLOW_S * 1.5)                                  # the drain is paused mid-batch
        assert 0 < len(held) < len(walk)
        await c.recover(live.append, day, 0)                               # replays the spool's tip, ends the hold
        await drain
    asyncio.run(go())
    assert len(live) == len(walk) and len(held) == len(walk)               # bar path once (recover), display all
    assert c.acked_seq == spool.last_seq == len(walk) and acks == [len(walk)]   # recover's ack only


# 3 ------------------------------------------------------------------------------------------------------------------
def test_a_hold_that_starts_during_a_paused_drain_takes_the_rest_and_no_ack_is_written(tmp_path):
    c, _port, spool = make(tmp_path)
    fed, held = [], []
    walk = _walk()

    async def go():
        c._on_tick(walk)
        drain = asyncio.create_task(c._drain(_slow(fed)))
        await asyncio.sleep(SLOW_S * 1.5)
        c.hold(held.append)                                                # start_session begins
        await drain
    asyncio.run(go())
    day = datetime.now(IST).date()
    assert fed and held and len(fed) + len(held) == len(walk)              # old head: all 30 went to the bar path
    assert read_ack(tmp_path, day) == 0 and c.acked_seq == 0               # old head: acked: the replay skips them
    assert spool.last_seq == len(walk)
    # start_session goes on: new bar path (builders reset), replay from the checkpoint; every tick of the batch reaches
    # it exactly once and the ack ends at the spool's tip
    rebuilt = []
    assert asyncio.run(c.recover(rebuilt.append, day, c.checkpoint(day))) == len(walk)
    assert [t.ts_exchange for t in rebuilt] == [t.ts_exchange for t in fed + held]
    assert read_ack(tmp_path, day) == c.acked_seq == spool.last_seq == len(walk) and c.held is False


# 3b (review 2) --------------------------------------------------------------------------------------------------------
def test_a_bars_read_mid_drain_waits_for_its_stocks_spooled_tick(tmp_path):
    """Drain paused before stock B's first 10:05 tick (spooled, not fed): GET /bars/{B} used to answer at once with
    complete_through 10:04 and no 10:04 bar (ideas' bar_source then saw the candle one close late). It now waits for
    that tick (at most loop_slice.READ_WAIT_S) and answers with 10:04 closed, still inside broker's 0.25 s."""
    eng, rt, clock = make_bars_engine(tmp_path, at(10, 5, 1), today_count=49)   # B = AAA (token 11): 09:15 .. 10:03
    bars_tick(rt, at(10, 4, 30))                                            # B's 10:04 minute is open
    c, _fake, _spool = make(tmp_path / "c")
    eng.collector = c
    slow = []

    def sink(t):                                                           # the engine's bar path for this test
        if t.symbol == "AAA":
            for bar in rt.builder.on_tick(t):
                rt.stack.add_1m(bar)
        else:
            time.sleep(SLOW_S)                                             # stock A's heavy 5-minute close
            slow.append(t)
    walk = [kite_tick(22, at(10, 5, 0) + timedelta(milliseconds=10 * i), 500.0 + i) for i in range(4)]
    walk.append(kite_tick(11, at(10, 5, 0, ) + timedelta(milliseconds=500), 101.5))

    async def go():
        c._on_tick(walk)
        drain = asyncio.create_task(c._drain(sink))
        await asyncio.sleep(0.005)                                         # paused after A's first close
        assert 0 < len(slow) < 4
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service.create_app(eng)),
                                     base_url="http://collector") as client:
            asked = time.perf_counter()
            reply = await client.get("/bars/11", headers=service_headers())
            took = time.perf_counter() - asked
        await drain
        return reply.json(), took
    with at_rest() as rest:   # 19 Nov 05:41 gate: failed beside the nightly snapshot, passed alone
        payload, took = asyncio.run(go())
    assert payload["complete_through"] == at(10, 5).astimezone(UTC).isoformat()     # old head: 10:04
    assert payload["bars"][-1]["ts_open"] == at(10, 4).astimezone(UTC).isoformat()  # old head: 10:03
    assert rest(took) < 0.25, (took, rest.slowdown)


# 4 ------------------------------------------------------------------------------------------------------------------
def test_a_cancel_mid_drain_feeds_the_rest_and_acks_before_the_run_ends(tmp_path):
    c, fake, spool = make(tmp_path)
    got = []
    walk = _walk()

    async def go():
        task = asyncio.create_task(c.run(_slow(got)))
        while not fake.running:
            await asyncio.sleep(0.005)
        fake.push(walk)
        while len(got) < 2:
            await asyncio.sleep(0.005)
        task.cancel()                                                      # shutdown lands inside the paused drain
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go())
    day = datetime.now(IST).date()
    assert len(got) == len(walk)                                           # old head: the rest were never fed
    assert read_ack(tmp_path, day) == spool.last_seq == len(walk)          # old head: no ack: a restart re-feeds them


# 5 ------------------------------------------------------------------------------------------------------------------
def test_a_stock_not_fed_yet_at_a_close_says_its_last_minute_is_still_open(tmp_path):
    """Mid-drain at 10:05:00.x stock B's first 10:05 tick is not fed yet: /bars must not claim 10:04 closed (the
    market-data side, test_t3864_stream_tail_ended_bucket, then goes to Kite rather than return a short 10:00 bucket)."""
    eng, rt, clock = make_bars_engine(tmp_path, at(10, 5, 1), today_count=49)   # 09:15 .. 10:03 closed
    bars_tick(rt, at(10, 4, 30))                                            # B's 10:04 minute is open
    status, payload = body(eng)
    assert status == 200 and payload["complete_through"] == at(10, 4).astimezone(UTC).isoformat()
    assert payload["bars"][-1]["ts_open"] == at(10, 3).astimezone(UTC).isoformat()


# 6 ------------------------------------------------------------------------------------------------------------------
def test_a_real_ticks_read_is_answered_in_time_during_a_slow_drain_and_flush(tmp_path):
    clock = [at(10, 5, 2)]
    eng, _port, _gw = make_engine(tmp_path, clock)
    eng.warmup["state"] = "done"
    c, _fake, _spool = make(tmp_path / "c")
    eng.collector = c

    unit = 0.01      # ~one stock's 5-minute close (live 17 Nov: ~2 s for ~220 stocks)

    class Slow:
        def flush(self, now):
            time.sleep(unit)
            return []
    eng.runtimes = {f"S{i}": SimpleNamespace(builder=Slow(), has_fut=False,
                                             stack=SimpleNamespace(flush=lambda now, grace: {})) for i in range(60)}
    eng._bars_only = lambda: []
    app = SimpleNamespace(collector=c, disabled=False)
    times = []

    def sink(_t):
        time.sleep(unit)

    async def go():
        c._on_tick(random_walk(11, ist(2026, 10, 6, 9, 15), 10))            # 60 ticks
        drain = asyncio.create_task(c._drain(sink))                         # 0.6 s of bar-close work
        flush = asyncio.create_task(eng._flush_quiet(clock[0]))             # and 0.6 s of quiet closes
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service.create_app(app)),
                                     base_url="http://collector") as client:
            await asyncio.sleep(0.01)
            for _ in range(3):
                asked = time.perf_counter()
                reply = await client.post("/ticks/latest", params={"tokens": "11"}, headers=service_headers())
                times.append(time.perf_counter() - asked)
                assert reply.status_code == 200
        await drain
        await flush
    with at_rest() as rest:
        asyncio.run(go())
    assert rest(max(times)) < 0.25, (times, rest.slowdown)                  # market-data's budget is 0.3 s
