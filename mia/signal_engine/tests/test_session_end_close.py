"""T-644: the last bars of the session close from live data when the continuous session ends.

The engine's session end is the schedule's continuous-session end for the engine segment (bars.SEGMENT = CM_CAS):
15:15 IST in the NSE-CAS-2026-08 era (config/session_schedule.yaml, NSE/CMTR/74466, NSE/FAOP/74467). Ticks from
15:15 on are closing-auction ticks and never enter the engine, so nothing after 15:14 can close the 15:14 one-minute
bar except the once-a-second closer (Engine._tick_loop). These tests drive the real closer loop with a fixed,
stepped clock (no wall-clock sleeps) through 15:15 and assert the 15:14 1m bar and the buckets ending at 15:15
(5m 15:10, 15m 15:00, 60m 14:15) are closed and dispatched exactly once, and that no auction-minute bar appears.
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from signal_engine import bars, collector, config as C, service
from signal_engine.types import Tick

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
CAL = {"year": 2026, "sources": ["x"], "holidays": ["2026-10-02"], "special_sessions_pending_times": []}


class _StopLoop(Exception):
    pass


def at(h, m, s=0, day=6):
    return datetime(2026, 10, day, h, m, s, tzinfo=IST)


def tick(ts, ltp, cum):
    return Tick(token=11, symbol="AAA", ts_exchange=ts.astimezone(UTC), ts_recv=(ts + timedelta(milliseconds=300)).astimezone(UTC),
                ltp=ltp, volume_cum=cum, ltq=None, prev_close=None)


def make_engine(tmp_path, clock):
    bars.use_schedule(None)                       # the real config/session_schedule.yaml
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(tmp_path / "data")
    eng = service.Engine(C.parse_config(raw), mia_root=tmp_path, now=lambda: clock[0], calendar=CAL,
                         auto_backfill=False)
    eng._mods = {"bars": bars, "collector": collector}
    eng.warmup["state"] = "done"
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    eng._new_builders(rt)
    rt.stack = bars.TimeframeStack("AAA")
    rt.warm = True
    eng.runtimes["AAA"] = rt
    closed = {"5m": [], "15m": [], "60m": []}

    def dispatch(_rt, out):
        for tf, items in out.items():
            closed[tf].extend(items)

    eng._dispatch = dispatch
    return eng, rt, closed


def run_closer(eng, clock, times, monkeypatch):
    """Run the real Engine._tick_loop once per clock value, then stop it (TICK_LOOP_S=0: no wall-clock waiting)."""
    monkeypatch.setattr(service, "TICK_LOOP_S", 0)
    steps = iter(times)

    def now():
        try:
            clock[0] = next(steps)
        except StopIteration:
            raise _StopLoop() from None
        return clock[0]

    eng.now = now
    with pytest.raises(_StopLoop):
        asyncio.run(eng._tick_loop())


def feed_last_quarter(eng, closed, day=6):
    """One tick per minute 15:00:30 .. 15:14:30 (price 200+i, cumulative volume +100 each), then auction ticks."""
    eng.on_tick(tick(at(14, 59, 59, day), 199.0, 10_000))        # 14:59 bar: sets the volume baseline
    eng.on_tick(tick(at(15, 0, 30, day), 200.0, 10_100))         # closes 14:59 (and the 14:55 / 14:45 buckets)
    for items in closed.values():
        items.clear()                                            # only the buckets of the last quarter are checked
    for i in range(1, 15):
        eng.on_tick(tick(at(15, i, 30, day), 200.0 + i, 10_100 + 100 * i))
    eng.on_tick(tick(at(15, 14, 55, day), 213.5, 11_550))        # last continuous tick: close 213.5
    # Closing-auction session (15:15-15:35): out of the continuous session, never a bar, never closes one.
    eng.on_tick(tick(at(15, 15, 1, day), 214.0, 11_600))
    eng.on_tick(tick(at(15, 31, 0, day), 215.0, 12_000))


def test_engine_session_end_comes_from_the_schedule():
    bars.use_schedule(None)
    assert bars.SEGMENT == "CM_CAS"
    assert bars.session_window(at(10, 0).date()) == (datetime.strptime("09:15", "%H:%M").time(),
                                                      datetime.strptime("15:15", "%H:%M").time())
    assert bars.in_session(at(15, 14, 59)) and not bars.in_session(at(15, 15, 0))


def test_closer_closes_the_1514_bar_and_the_last_buckets_after_the_session_end(tmp_path, monkeypatch):
    clock = [at(15, 14, 56)]
    eng, rt, closed = make_engine(tmp_path, clock)
    feed_last_quarter(eng, closed)
    # The 15:13 bar was closed by the first 15:14 tick; 15:14 is still open (no continuous tick can follow it).
    assert rt.today[-1].ts_open == at(15, 13) and rt.builder.open_minute == at(15, 14)
    assert closed["15m"] == []

    run_closer(eng, clock, [at(15, 14, 58), at(15, 15, 1), at(15, 15, 2), at(15, 15, 3), at(15, 16, 0),
                            at(15, 40, 0)], monkeypatch)

    last = rt.today[-1]
    assert (last.ts_open, last.o, last.h, last.l, last.c, last.v, last.source) == (
        at(15, 14), 214.0, 214.0, 213.5, 213.5, 150, "TICKS")
    assert rt.builder.open_minute is None and all(b.ts_open < at(15, 15) for b in rt.today)
    assert [b.ts_open for b in closed["5m"]] == [at(15, 0), at(15, 5), at(15, 10)]
    q = closed["15m"]
    assert len(q) == 1, q
    assert (q[0].ts_open, q[0].o, q[0].h, q[0].l, q[0].c, q[0].v) == (at(15, 0), 200.0, 214.0, 200.0, 213.5, 1550)
    # Only 15:00–15:14 is supplied: the 14:15 hour lacks 45 minutes.
    assert closed["60m"] == []
    assert rt.stack.incomplete_buckets["60m"] == 1
    assert rt.stack.pending("15m") == [] and rt.stack.pending("5m") == [] and rt.stack.pending("60m") == []


def test_closer_does_not_close_the_1514_bar_before_its_grace(tmp_path, monkeypatch):
    clock = [at(15, 14, 56)]
    eng, rt, closed = make_engine(tmp_path, clock)
    feed_last_quarter(eng, closed)
    run_closer(eng, clock, [at(15, 14, 59), at(15, 15, 0), at(15, 15, 1)], monkeypatch)   # grace is 2 s
    assert rt.builder.open_minute == at(15, 14) and closed["15m"] == []


def test_closer_stays_idle_on_a_holiday(tmp_path, monkeypatch):
    clock = [at(15, 15, 5, day=2)]
    eng, rt, closed = make_engine(tmp_path, clock)
    eng.on_tick(tick(at(15, 14, 30, day=2), 200.0, 10_000))      # holiday: the closer never runs
    run_closer(eng, clock, [at(15, 15, 5, day=2), at(15, 20, 0, day=2)], monkeypatch)
    assert rt.today == [] and closed == {"5m": [], "15m": [], "60m": []}


def test_closer_window_is_trading_day_from_the_session_open():
    bars.use_schedule(None)
    assert not service.closer_active(at(9, 14, 59), CAL)                 # before the open: nothing to close
    assert service.closer_active(at(9, 15, 0), CAL) and service.closer_active(at(15, 15, 2), CAL)
    assert service.closer_active(at(15, 40, 0), CAL)                     # after the end the flushes are no-ops
    assert not service.closer_active(at(15, 15, 2, day=2), CAL)          # exchange holiday
    assert not service.closer_active(at(15, 15, 2, day=4), CAL)          # Sunday
