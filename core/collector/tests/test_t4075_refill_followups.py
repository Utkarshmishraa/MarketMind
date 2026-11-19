"""T-4075 items 1-3 (follow-ups of T-4045, 18 Nov 2026), each failing on the old code:
1. a socket outage of several minutes marked a hole on every symbol but refilled only those that had ticked before the
   break, so the others kept their hole (and Kite history as their source) all day: every marked symbol is refilled;
2. a one-minute break in the stocks' last minute (15:14 on a CAS-era day) settles after their close and was never
   queued or run by the "in session" rule: it is queued and run while the stream still trades (to the F&O close);
3. the day's breaks and what was refilled are in /health (``gap_refills``) for the Data collection card.
SIMULATED stream bars and history, a fixed clock; no Kite, no network."""
import asyncio
from datetime import timezone
from types import SimpleNamespace

import pyarrow  # noqa: F401
import polars  # noqa: F401
import duckdb  # noqa: F401
import numba  # noqa: F401

from collector import bars as bars_mod, service
from collector.collector import GapEvent
from collector.tests.fake_ticker import FakeTicker
from collector.tests.test_service import CAL, FakeGateway, at, make_cfg, make_engine
from collector.types import Bar

UTC = timezone.utc


class _Collector:
    def __init__(self, symbols):
        self.gap_open_symbols = set(symbols)
        self.gaps = []

    def clear_gap(self, symbols):
        self.gap_open_symbols -= set(symbols)


def _engine(tmp_path, clock, fetch, symbols=("AAA", "BBB")):
    eng, _port, _gw = make_engine(tmp_path, clock)
    for i, sym in enumerate(symbols):
        rt = service.SymbolRuntime(sym, 11 + i, "STOCK", False)
        rt.stack = object()
        eng.runtimes[sym] = rt
    eng.collector = _Collector(symbols)
    eng.auto_backfill = True

    class Limiter:
        calls = 1

    async def merge(rt, sym, day, rec, limiter, sessions):
        return None

    eng._mods = {"warmup": SimpleNamespace(RateLimiter=lambda *a, **k: Limiter()), "bars": bars_mod}
    eng._fetch = fetch
    eng._sessions_needed = lambda: 3
    eng._merge_reconciled = merge
    eng.warmup.update(state="done", rest_calls=0, failed=0)
    return eng


async def _drain(eng):
    while eng.refill_tasks:
        await asyncio.gather(*list(eng.refill_tasks))


def test_a_symbol_that_had_not_ticked_before_the_break_is_refilled_too(tmp_path):
    clock = [at(11, 10)]                              # the break's minutes have settled at Kite
    asked = []

    async def fetch(_token, symbol, start, end, _limiter):
        asked.append((symbol, start, end))
        return [Bar(symbol, "1m", at(11, m), 100.0, 101.0, 99.0, 100.0, 1000, "KITE", 0) for m in (3, 4, 5)]
    eng = _engine(tmp_path, clock, fetch)
    minutes = (at(11, 3), at(11, 4), at(11, 5))
    event = GapEvent(at(11, 3, 33).astimezone(UTC), at(11, 5, 40).astimezone(UTC), 127.0, minutes, ("AAA",))

    async def run():
        eng._on_gap(event)                            # BBB had not ticked yet: it is not in event.symbols
        assert eng.runtimes["BBB"].bar_holes == [(at(11, 3), at(11, 6))]
        await _drain(eng)

    asyncio.run(run())
    assert [a[0] for a in asked] == ["AAA", "BBB"]    # old: AAA only
    assert all((start, end) == (at(11, 3), at(11, 5)) for _s, start, end in asked)
    assert eng.runtimes["BBB"].bar_holes == [] and eng.runtimes["BBB"].gap_pending is False   # old: a hole all day
    assert eng.runtimes["AAA"].bar_holes == [] and eng.collector.gap_open_symbols == set()


def test_a_break_in_the_stocks_last_minute_is_refilled_after_their_close(tmp_path):
    clock = [at(15, 15, 5)]                           # the socket came back five seconds after the stocks' close
    asked = []

    async def fetch(_token, symbol, start, end, _limiter):
        asked.append((symbol, start, end))
        return [Bar(symbol, "1m", at(15, 14), 100.0, 101.0, 99.0, 100.0, 1000, "KITE", 0)]
    eng = _engine(tmp_path, clock, fetch, symbols=("AAA",))
    event = GapEvent(at(15, 14, 50).astimezone(UTC), clock[0].astimezone(UTC), 15.0, (at(15, 14),), ("AAA",))

    async def run():
        eng._on_gap(event)
        assert len(eng._minute_refills) == 1          # old: never queued (the stocks' session was over)
        assert eng._run_minute_refills(clock[0]) == 0           # Kite's 15:14 candle has not settled yet
        assert eng._minute_refills[0]["at"] > at(15, 15)
        assert eng._run_minute_refills(at(15, 17)) == 1         # old: never run after 15:15
        await _drain(eng)
        assert eng._run_minute_refills(at(15, 41)) == 0

    asyncio.run(run())
    assert asked == [("AAA", at(15, 14), at(15, 14))] and eng.runtimes["AAA"].bar_holes == []
    view = eng.gap_refills_view(at(15, 20))
    assert view["minute_refills"]["passes"] == 1 and view["minute_refills"]["refilled"] == 1
    assert view["minute_refills"]["waiting"] == 0 and view["symbols_with_a_hole"] == 0


def test_health_lists_the_days_breaks_and_refills(tmp_path):
    clock = [at(11, 27, 16)]

    async def fetch(*_a):
        return []
    eng = _engine(tmp_path, clock, fetch, symbols=("AAA",))
    event = GapEvent(at(11, 27, 1).astimezone(UTC), clock[0].astimezone(UTC), 15.5, (at(11, 27),), ("AAA", "X"))
    eng.collector.gaps.append(event)
    eng._on_gap(event)
    view = eng.gap_refills_view(clock[0])
    assert view["breaks"] == [{"from": "11:27:01", "to": "11:27:16", "seconds": 15.5, "cause": "ws_outage",
                               "symbols": 2, "minutes": 1}] and view["breaks_today"] == 1
    assert view["minute_refills"] == {"day": "2026-10-06", "passes": 1, "capped": 0, "refilled": 0, "failed": 0,
                                      "waiting": 1, "running": False, "day_cap": service.MINUTE_REFILL_DAY_CAP}
    assert view["symbols_with_a_hole"] == 1 and view["range_refills"]["waiting"] == 0
    next_day = eng.gap_refills_view(at(11, 27) + service.timedelta(days=1))
    assert next_day["breaks"] == [] and next_day["minute_refills"]["passes"] == 0
    plain = service.Engine(make_cfg(tmp_path / "p"), mia_root=tmp_path, port=FakeTicker(), credentials=lambda: ("k", "t"),
                           now=lambda: at(10, 0), gateway=FakeGateway(), calendar=CAL, auto_backfill=False)
    assert plain.health()["gap_refills"]["breaks"] == []          # old: no such block in /health
