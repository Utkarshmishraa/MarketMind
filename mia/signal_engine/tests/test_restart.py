"""T-281: a mid-session restart (REST back-fill + spool replay) must not duplicate the forming minute, and an old undelivered trigger
found while replaying the spool must leave evidence (STALE) instead of vanishing. Also the live reconcile sample wiring."""
import asyncio
from datetime import timedelta

import httpx
import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("polars")
pytest.importorskip("duckdb")
pytest.importorskip("numba")

from signal_engine import service
from signal_engine.gateway import Gateway
from signal_engine.tests.fake_ticker import FakeTicker, kite_tick
from signal_engine.tests.test_service import CAL, FakeGateway, at, feed_minutes, make_cfg, until, write_history
from signal_engine.types import Bar, Condition, Signal


def first_session(tmp_path, clock):
    """Engine 1 ticks 10:00..10:06 (spooled to disk) and goes down: the 'crash'."""
    async def run():
        hist = tmp_path / "hist"
        write_history(hist)
        port = FakeTicker()
        eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, port=port, credentials=lambda: ("k", "t"),
                             now=lambda: clock[0], gateway=FakeGateway(), history_dir=hist, calendar=CAL, auto_backfill=False,
                             collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01, "in_session": lambda e: True})
        await eng.start()
        eng.run_background()
        assert await until(lambda: eng.warmup["state"] == "done") and await until(lambda: port.running)
        feed_minutes(port, clock, 0, 7)
        assert await until(lambda: eng.collector.stats()["ticks_in"] >= 7)
        await asyncio.sleep(0.3)
        await eng.shutdown()

    asyncio.run(run())


def second_engine(tmp_path, clock, fetch=None, gateway=None):
    hist = tmp_path / "hist"
    port = FakeTicker()
    eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, port=port, credentials=lambda: ("k", "t"), now=lambda: clock[0],
                         gateway=gateway, history_dir=hist, calendar=CAL, auto_backfill=fetch is not None, fetch=fetch,
                         collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01, "in_session": lambda e: True})
    return eng, port


def rest_bars(first, last):
    out = []
    for i in range(first, last + 1):
        px = 100.0 + i * 0.1
        out.append(Bar("AAA", "1m", at(10, i), px, px + 0.1, px - 0.1, px, 5000, "HIST", 0))
    return out


def test_restart_does_not_duplicate_minutes_and_keeps_the_forming_bar(tmp_path):
    clock = [at(10, 0, 5)]
    first_session(tmp_path, clock)
    clock[0] = at(10, 7, 10)

    async def fetch(token, symbol, start, end):
        return rest_bars(0, 6)                                     # Kite already has 10:00..10:06 (the forming 10:07 is not in it)

    async def run():
        eng, port = second_engine(tmp_path, clock, fetch=fetch, gateway=FakeGateway())
        await eng.start()
        eng.run_background()
        assert await until(lambda: eng.warmup["state"] == "done"), eng.warmup
        rt = eng.runtimes["AAA"]
        after_recovery = [b.ts_open for b in rt.today]
        dup_after_recovery = rt.dup_minutes
        assert await until(lambda: port.running)
        for m in (7, 8):                                           # the forming minute 10:07 gets its ticks, then 10:08 closes it
            clock[0] = at(10, m, 31)
            port.push([kite_tick(11, at(10, m, 30), 101.0 + m * 0.01, volume=6000 + m * 100, prev_close=99.5)])
        assert await until(lambda: any(b.ts_open == at(10, 7) for b in rt.today))
        today = list(rt.today)
        await eng.shutdown()
        return after_recovery, dup_after_recovery, today

    after_recovery, dups, today = asyncio.run(run())
    stamps = [b.ts_open for b in today]
    assert after_recovery == [at(10, m) for m in range(7)]         # exactly the REST minutes: the replayed spool minutes were skipped
    assert dups >= 6                                                # the spool replay did rebuild 10:00..10:05, and they were ignored
    assert stamps == sorted(set(stamps)) and stamps[-1] == at(10, 7)      # no duplicate minute, the forming bar was kept and closed once
    assert all(b.source == "HIST_BACKFILL" for b in today if b.ts_open < at(10, 7))   # the Kite bar stays authoritative
    assert today[-1].source == "TICKS"


def test_old_undelivered_trigger_is_recorded_stale_not_silently_dropped(tmp_path):
    clock = [at(10, 0, 5)]
    first_session(tmp_path, clock)
    clock[0] = at(10, 30, 0)                                       # restart 24+ minutes later: the trigger is far older than 5 minutes

    async def run():
        eng, port = second_engine(tmp_path, clock, fetch=None, gateway=None)
        await eng.start()
        posted = []                                                # a REAL Gateway with a fake network: it must store STALE and never post
        eng.gateway = Gateway(eng.cfg, client=httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: posted.append(request) or httpx.Response(500))), store=eng.state_store, clock=lambda: clock[0])
        calls = []
        real = eng._mods["state"].step

        def forced(st, ctx, cfg, *, emit=True, token=0):
            ns, tr, sig = real(st, ctx, cfg, emit=emit, token=token)
            calls.append(emit)
            if emit and sig is None and len(calls) == 1:
                b = ctx.bar5
                sig = Signal("feedfacefeedface", ctx.symbol, token, "CE", "2026-10-06", b, b.c, b.l - 1, ctx.pdc,
                             (Condition("macro_ema200_15m", "x", True, 1.0, 0.5),), cfg.hash, {"warm": True})
            return ns, tr, sig

        eng._mods["state"].step = forced
        eng.run_background()
        assert await until(lambda: eng.warmup["state"] == "done"), eng.warmup
        assert await until(lambda: eng.state_store.signals("2026-10-06"))
        rows = eng.state_store.signals("2026-10-06")
        await eng.shutdown()
        return calls, rows, posted

    calls, rows, posted = asyncio.run(run())
    assert calls and calls[0] is True                              # replayed bars older than the age limit are still evaluated for emission
    assert [r["signal_id"] for r in rows] == ["feedfacefeedface"] and rows[0]["delivery"] == "STALE"   # evidence kept
    assert posted == []                                            # nothing was sent anywhere


def test_stale_age_rule_outside_recovery_is_unchanged(tmp_path):
    clock = [at(10, 0, 5)]

    async def run():
        hist = tmp_path / "hist"
        write_history(hist)
        eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, port=FakeTicker(), credentials=lambda: ("k", "t"),
                             now=lambda: clock[0], gateway=FakeGateway(), history_dir=hist, calendar=CAL, auto_backfill=False,
                             collector_kwargs={"clock": lambda: clock[0].timestamp(), "poll_s": 0.01, "in_session": lambda e: True})
        await eng.start()
        rt = eng.runtimes["AAA"]
        eng.warmup["state"] = "done"
        rt.warm = True
        close = at(10, 5)
        clock[0] = close + timedelta(minutes=9)
        live = eng._emit_allowed(rt, close)
        eng.recovering = True
        recovering = eng._emit_allowed(rt, close)
        await eng.shutdown()
        return live, recovering

    assert asyncio.run(run()) == (False, True)


# ---- live reconcile sample ---------------------------------------------------------------------------------------------------
def test_reconcile_sample_is_off_by_default_and_read_only_when_on(tmp_path):
    clock = [at(10, 0, 5)]
    first_session(tmp_path, clock)
    clock[0] = at(10, 8, 10)
    calls = []
    dirty = {"on": False}                                          # Kite "changes its mind" about 10:03 after the engine installed it

    async def fetch(token, symbol, start, end):
        calls.append((token, start, end))
        bars = rest_bars(0, 6)
        return [Bar(b.symbol, b.tf, b.ts_open, b.o, b.h, b.l, b.c + (5.0 if dirty["on"] and b.ts_open.minute == 3 else 0), b.v,
                    b.source, 0) for b in bars]

    async def run():
        eng, port = second_engine(tmp_path, clock, fetch=fetch, gateway=FakeGateway())
        assert eng.cfg.reconcile.live_enabled is False
        await eng.start()
        eng.run_background()
        assert await until(lambda: eng.warmup["state"] == "done")
        rt = eng.runtimes["AAA"]
        before = list(rt.today)
        n_before = len(calls)
        dirty["on"] = True
        await eng._session_tick()
        assert len(calls) == n_before and eng.reconcile_last is None           # default: no Kite call, nothing recorded
        report = await eng.reconcile_sample(at(10, 8).date())
        health = eng.health()
        await eng.shutdown()
        return report, health, before, list(rt.today)

    report, health, before, after = asyncio.run(run())
    assert report is not None and report["symbols"] == 1 and report["status"] == "MISMATCH"
    assert report["mismatched"] >= 1 and report["worst"][0]["ts"] == "10:03"
    assert health["reconcile"]["status"] == "MISMATCH" and health["reconcile"]["day"] == "2026-10-06"
    assert after == before                                                      # read-only: no bar replaced or installed
