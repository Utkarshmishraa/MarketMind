"""T-2494 (market-data ingestion audit, 31 Oct 2026): a gap refill of the collector waits for the gap's last minute to
settle at Kite, is retried when it fails, runs one at a time per symbol, never reopens a newer gap, and is held while
it runs. SIMULATED fetches and a fixed clock; no Kite, no network."""
import asyncio
from datetime import timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("polars")
pytest.importorskip("duckdb")
pytest.importorskip("numba")

from signal_engine import service
from signal_engine.collector import GapEvent
from signal_engine.tests.test_service import DAY, at, make_engine


class _Collector:
    def __init__(self, symbols=("AAA",)):
        self.gap_open_symbols = set(symbols)

    def clear_gap(self, symbols):
        self.gap_open_symbols -= set(symbols)


def _engine(tmp_path, clock, fetch):
    eng, _port, _gw = make_engine(tmp_path, clock)
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    rt.stack = object()
    eng.runtimes["AAA"] = rt
    eng.collector = _Collector()
    eng.auto_backfill = True

    class Limiter:
        calls = 1

    eng._mods = {
        "warmup": SimpleNamespace(RateLimiter=lambda *args, **kwargs: Limiter(), load_minute_history=lambda *args: []),
        "bars": SimpleNamespace(reconcile=lambda *args, **kwargs: SimpleNamespace(replace=[], backfill=[])),
    }
    eng._fetch = fetch
    eng._sessions_needed = lambda: 3
    eng._history_path = lambda _symbol: tmp_path / "unused.json"
    eng._prev_extra = lambda *_args: []
    eng._build_series = lambda *_args: object()
    eng._install = lambda *_args: None
    eng.warmup.update(state="done", rest_calls=0, failed=0)
    return eng, rt


def _gap(first, last, end):
    minutes = tuple(first + timedelta(minutes=i) for i in range(int((last - first).total_seconds() // 60) + 1))
    return GapEvent(first.astimezone(timezone.utc), end.astimezone(timezone.utc), (end - first).total_seconds(),
                    minutes, ("AAA",))


def test_the_reconnect_minute_is_refilled_once_it_has_settled(tmp_path):
    clock = [at(11, 30, 5)]                              # the socket came back at 11:30:05
    requested = []

    async def fetch(_token, _symbol, start, end, _limiter):
        requested.append((start, end))
        return []
    eng, rt = _engine(tmp_path, clock, fetch)

    async def run():
        eng._on_gap(_gap(at(11, 27), at(11, 30), clock[0]))
        await asyncio.sleep(0)
        await asyncio.gather(*eng.refill_tasks)
        assert requested == [] and rt.gap_pending is True          # old code: (11:27, 11:29) now, 11:30 never
        clock[0] = at(11, 31, 1)                                   # 11:30 ended, not settled yet (grace)
        assert eng._run_due_refills(clock[0]) == 0
        clock[0] = at(11, 31, 15)
        assert eng._run_due_refills(clock[0]) == 1
        await asyncio.gather(*eng.refill_tasks)

    asyncio.run(run())
    assert requested == [(at(11, 27), at(11, 30))]
    assert rt.gap_pending is False and eng.collector.gap_open_symbols == set()


def test_a_failed_refill_is_retried_until_it_succeeds(tmp_path):
    clock = [at(11, 40)]
    answers = [RuntimeError("market-data timed out"), []]
    requested = []

    async def fetch(_token, _symbol, start, end, _limiter):
        requested.append((start, end))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    eng, rt = _engine(tmp_path, clock, fetch)

    async def run():
        eng._on_gap(_gap(at(11, 27), at(11, 30), at(11, 30, 5)))
        await asyncio.sleep(0)
        await asyncio.gather(*eng.refill_tasks)
        assert rt.gap_pending is True and "AAA" in eng.collector.gap_open_symbols
        entry = eng._refill_due["AAA"]                             # old code: nothing; gap-open for the rest of the day
        assert entry["attempts"] == 1 and entry["at"] == at(11, 40) + timedelta(seconds=service.REFILL_RETRY_S[0])
        assert eng._run_due_refills(at(11, 40, 10)) == 0
        clock[0] = at(11, 40, 31)
        assert eng._run_due_refills(clock[0]) == 1
        await asyncio.gather(*eng.refill_tasks)

    asyncio.run(run())
    assert requested == [(at(11, 27), at(11, 30))] * 2
    assert rt.gap_pending is False and eng.collector.gap_open_symbols == set() and eng._refill_due == {}


def test_two_refills_of_one_symbol_never_overlap(tmp_path):
    clock = [at(11, 40)]
    log, release = [], None

    async def fetch(_token, _symbol, start, end, _limiter):
        log.append(("start", start))
        if start == at(11, 10):
            await release.wait()
        log.append(("end", start))
        return []
    eng, rt = _engine(tmp_path, clock, fetch)

    async def run():
        nonlocal release
        release = asyncio.Event()
        first = asyncio.create_task(eng._backfill(["AAA"], DAY, gap_start=at(11, 10), gap_end=at(11, 12)))
        await asyncio.sleep(0.01)
        second = asyncio.create_task(eng._backfill(["AAA"], DAY, gap_start=at(11, 20), gap_end=at(11, 22)))
        await asyncio.sleep(0.01)
        # old code: the second fetch started while the first was in flight, and its install dropped the first's minutes
        assert log == [("start", at(11, 10))]
        release.set()
        await asyncio.gather(first, second)

    asyncio.run(run())
    assert log == [("start", at(11, 10)), ("end", at(11, 10)), ("start", at(11, 20)), ("end", at(11, 20))]


def test_a_refill_of_an_older_gap_does_not_reopen_a_newer_one(tmp_path):
    clock = [at(11, 40)]
    gate = None

    async def fetch(_token, _symbol, start, end, _limiter):
        await gate.wait()
        return []
    eng, rt = _engine(tmp_path, clock, fetch)

    async def run():
        nonlocal gate
        gate = asyncio.Event()
        eng._on_gap(_gap(at(11, 10), at(11, 12), at(11, 12, 30)))
        await asyncio.sleep(0.01)
        eng.auto_backfill = False                                  # the newer gap's refill is not run in this test
        eng._on_gap(_gap(at(11, 38), at(11, 39), at(11, 39, 50)))
        gate.set()
        await asyncio.gather(*eng.refill_tasks)

    asyncio.run(run())
    # old code: the 11:10 refill finished, set gap_pending False and cleared the collector's gap while 11:38-11:39 open
    assert rt.gap_pending is True and "AAA" in eng.collector.gap_open_symbols


def test_a_gap_refill_task_is_held_while_it_runs(tmp_path):
    clock = [at(11, 40)]
    gate = None

    async def fetch(_token, _symbol, start, end, _limiter):
        await gate.wait()
        return []
    eng, _rt = _engine(tmp_path, clock, fetch)

    async def run():
        nonlocal gate
        gate = asyncio.Event()
        eng._on_gap(_gap(at(11, 10), at(11, 12), at(11, 12, 30)))
        await asyncio.sleep(0)
        held = len(eng.refill_tasks)                               # old code: a bare create_task, no reference kept
        gate.set()
        await asyncio.gather(*eng.refill_tasks)
        return held, len(eng.refill_tasks)

    assert asyncio.run(run()) == (1, 0)


def test_a_waiting_refill_of_an_earlier_day_is_dropped(tmp_path):
    clock = [at(11, 40)]

    async def fetch(*_args):
        return []
    eng, _rt = _engine(tmp_path, clock, fetch)
    eng._want_refill(["AAA"], DAY - timedelta(days=1), at(11, 0), at(11, 2), 1, at(11, 0))
    assert eng._run_due_refills(at(11, 40)) == 0 and eng._refill_due == {}
