"""T-2067 / architecture review 26 Oct Part 4 #1-#4: the capture path keeps capturing whatever the consumers do.

#4 restart replay: a mid-session restart replayed the whole day's spool synchronously on the event loop (26 Oct 14:13:
3.95 M ticks, 27 s with no drain and no HTTP answer, signals 7-8 min late) and a full queue dropped ticks before disk.
"""
import asyncio
import time
from datetime import date, datetime, timedelta, timezone

import pytest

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


def _engine(tmp_path, clock):
    from signal_engine.tests.test_service import make_engine
    return make_engine(tmp_path, clock)


def _spooled(tmp_path):
    return list(replay_spool(tmp_path / "data", DAY))


def test_review1_research_init_failing_still_captures_and_signals_go_on(tmp_path, monkeypatch):
    """Review #1: an invalid research spec file made Engine.start return before the collector was built, so the
    ticker never started while the container stayed healthy. Capture is built first; research off is a flag."""

    pytest.importorskip("numba")
    from signal_engine import research
    from signal_engine.tests.test_service import at, until

    def broken(*_a, **_k):
        raise ValueError("bad research spec")
    monkeypatch.setattr(research, "ResearchLab", broken)
    clock = [at(10, 0, 5)]
    eng, port, _gw = _engine(tmp_path, clock)

    async def run():
        await eng.start()
        eng.run_background()
        assert eng.collector is not None and eng.research is None
        assert await until(lambda: port.running) and await until(lambda: eng.warmup["state"] == "done")
        port.push([kite_tick(11, at(10, 0, 30), 100.5, 5000)])
        assert await until(lambda: eng.collector.stats()["ticks_in"] >= 1)
        health = eng.health()
        await eng.shutdown()
        return health

    health = asyncio.run(run())
    assert len(_spooled(tmp_path)) == 1
    assert health["research"] == {"enabled": False, "error": "ValueError"}


def test_review1_storage_failure_disables_signals_but_capture_keeps_spooling(tmp_path, monkeypatch):

    pytest.importorskip("numba")
    from signal_engine import state
    from signal_engine.tests.test_service import at, until

    def broken(*_a, **_k):
        raise OSError("engine.sqlite3 unreadable")
    monkeypatch.setattr(state, "StateStore", broken)
    clock = [at(10, 0, 5)]
    eng, port, _gw = _engine(tmp_path, clock)

    async def run():
        await eng.start()
        eng.run_background()
        assert eng.disabled and eng.collector is not None and eng.collector.held
        assert await until(lambda: port.running)
        port.push([kite_tick(11, at(10, 0, 30), 100.5, 5000)])
        assert await until(lambda: eng.collector.stats()["ticks_in"] >= 1)
        await eng.shutdown()

    asyncio.run(run())
    assert len(_spooled(tmp_path)) == 1                              # on disk; the bar path stays off (DISABLED)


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


def test_review2_a_consumer_exception_never_drops_the_websocket_or_a_tick(tmp_path, caplog):
    """Review #2: strategy/scanner/research code runs inside the tick drain; an exception there propagated out of
    ``run``, which stopped the WebSocket and restarted it 5 s later (a gap at every 5m close if it repeated)."""
    c, fake, _spool = make(tmp_path)
    got = []

    def sink(t):
        if t.volume_cum % 100 == 0:
            raise ZeroDivisionError("strategy bug")
        got.append(t.volume_cum)

    async def drive():
        task = asyncio.create_task(c.run(sink))
        assert await _wait(lambda: fake.running)
        for k in range(1, 301):
            fake.push([kite_tick(11, ist(2026, 10, 6, 9, 15 + k // 60, k % 60), 100.0, k)])
        assert await _wait(lambda: len(got) == 297)
        assert fake.running and fake.stopped == 0                   # the socket was never stopped
        c.stop()
        await asyncio.wait_for(task, 5)

    with caplog.at_level("ERROR"):
        asyncio.run(drive())
    assert fake.started == 1 and c.consumer_errors == 3 and c.stats()["consumer_errors"] == 3
    day = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    assert len(list(replay_spool(tmp_path, day))) == 300            # every tick on disk, the failed ones included
    failed = [r for r in caplog.records if getattr(r, "log_event", None) == "tick_consumer_failed"]
    assert len(failed) == 1 and failed[0].exc_info is not None      # logged once a minute, with its traceback


def _get_health(eng):
    import httpx
    from signal_engine import service

    async def get():
        app = service.create_app(eng)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            return await client.get("/health")
    return asyncio.run(get())


def test_review3_health_is_503_in_session_while_capture_is_off(tmp_path):
    """Review #3: /health answered 200 with no collector or no ticker, so the healthcheck, the watchdog and the deploy
    smoke counted a container that captured nothing as healthy."""
    pytest.importorskip("numba")
    from signal_engine.tests.test_service import at
    clock = [at(10, 0, 5)]
    eng, _port, _gw = _engine(tmp_path, clock)
    asyncio.run(eng.start())                                        # built, never run: the ticker never connects
    clock[0] = at(10, 1, 0)
    reply = _get_health(eng)                                        # inside the reconnect grace
    assert reply.status_code == 200 and reply.json()["capture"]["state"] == "TICKER_RECONNECTING"
    clock[0] = at(10, 3, 0)
    reply = _get_health(eng)
    cap = reply.json()["capture"]
    assert reply.status_code == 503 and cap["state"] == "TICKER_DOWN" and cap["in_session"] is True
    assert cap["ticker_connected"] is False and cap["down_s"] > cap["grace_s"] and cap["ticks_stale"] is True
    clock[0] = at(16, 30, 0)                                        # off-market: an idle ticker is by design
    reply = _get_health(eng)
    assert reply.status_code == 200 and reply.json()["capture"]["state"] == "OFF_MARKET"
    eng.collector = None                                            # in session with no collector at all
    clock[0] = at(11, 0, 0)
    reply = _get_health(eng)
    assert reply.status_code == 503 and reply.json()["capture"]["state"] == "NO_COLLECTOR"
    asyncio.run(eng.shutdown())


def test_review3_health_reports_capture_and_spool_lag_while_capturing(tmp_path):
    pytest.importorskip("numba")
    from signal_engine.tests.test_service import at, until
    clock = [at(10, 0, 5)]
    eng, port, _gw = _engine(tmp_path, clock)

    async def run():
        await eng.start()
        eng.run_background()
        assert await until(lambda: port.running) and await until(lambda: eng.warmup["state"] == "done")
        port.push([kite_tick(11, at(10, 0, 6), 100.5, 5000)])
        assert await until(lambda: eng.collector.acked_seq == 1)
        assert await until(lambda: eng.collector.stats()["capture"]["connected"])
        body = eng.health()
        await eng.shutdown()
        return body

    cap = asyncio.run(run())["capture"]
    assert cap["state"] == "CAPTURING" and cap["healthy"] and cap["ticker_connected"] and cap["down_s"] is None
    assert cap["spool_lag_ticks"] == 0 and cap["held"] is False


def test_review2_the_quiet_minute_closer_survives_an_exception(tmp_path, monkeypatch):
    from signal_engine import service
    from signal_engine.tests.test_service import at
    clock = [at(10, 0, 5)]
    eng, _port, _gw = _engine(tmp_path, clock)
    asyncio.run(eng.start())
    eng.warmup["state"] = "done"
    calls = []

    def flush(now):
        calls.append(now)
        if len(calls) == 1:
            raise KeyError("scanner bug")
        if len(calls) == 3:
            raise asyncio.CancelledError()
    eng._flush_quiet = flush
    monkeypatch.setattr(service, "TICK_LOOP_S", 0)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(eng._tick_loop())
    assert len(calls) == 3 and eng.tick_loop_errors == 1            # it went on after the first failure
    asyncio.run(eng.shutdown())
