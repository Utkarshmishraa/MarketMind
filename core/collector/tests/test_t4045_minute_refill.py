"""T-4045 (17 Nov 2026 15:00:11-15:00:16): a one-minute live-feed break left that minute a hole on every symbol for
the rest of the day (the single-bar rule skipped the refill). It is now refilled once from Kite's settled candle, in
session only, at most MINUTE_REFILL_DAY_CAP passes a day; a minute the stream built whole is never replaced and a
failed pass is one plain line. SIMULATED stream bars and history, a fixed clock; no Kite, no network."""
import asyncio
import logging
from datetime import timedelta, timezone
from types import SimpleNamespace

import pyarrow  # noqa: F401
import polars  # noqa: F401
import duckdb  # noqa: F401
import numba  # noqa: F401

from collector import bars as bars_mod, bars_read, service
from collector.collector import GapEvent
from collector.tests.test_service import at, make_engine
from collector.types import Bar
from shared.observability.console_text import sentence
from shared.observability.levels import ALERT, owner_level


class _Collector:
    def __init__(self, symbols=("AAA",)):
        self.gap_open_symbols = set(symbols)

    def clear_gap(self, symbols):
        self.gap_open_symbols -= set(symbols)


def _bar(minute, price, source="TICKS", ticks=30):
    return Bar("AAA", "1m", minute, price, price + 1, price - 1, price, 1000, source, ticks)


def _engine(tmp_path, clock, fetch, symbols=("AAA",)):
    eng, _port, _gw = make_engine(tmp_path, clock)
    for i, sym in enumerate(symbols):
        rt = service.SymbolRuntime(sym, 11 + i, "STOCK", False)
        rt.stack = object()
        eng.runtimes[sym] = rt
    eng.collector = _Collector(symbols)
    eng.auto_backfill = True

    class Limiter:
        calls = 1

    merged = []

    async def merge(rt, sym, day, rec, limiter, sessions):
        merged.append((sym, rec))

    eng._mods = {"warmup": SimpleNamespace(RateLimiter=lambda *a, **k: Limiter()), "bars": bars_mod}
    eng._fetch = fetch
    eng._sessions_needed = lambda: 3
    eng._merge_reconciled = merge
    eng.warmup.update(state="done", rest_calls=0, failed=0)
    return eng, merged


def _one_minute_break(minute, back_at, symbols=("AAA",)):
    return GapEvent(minute.astimezone(timezone.utc), back_at.astimezone(timezone.utc), 15.5, (minute,), symbols)


async def _drain(eng):
    while eng.refill_tasks:
        await asyncio.gather(*list(eng.refill_tasks))


def test_a_one_minute_break_is_refilled_once_after_the_minute_settles(tmp_path):
    clock = [at(11, 27, 16)]                          # the socket came back inside 11:27
    requested = []

    async def fetch(_token, _symbol, start, end, _limiter):
        requested.append((start, end))
        return [_bar(at(11, 27), 101.0, "KITE")]
    eng, merged = _engine(tmp_path, clock, fetch)
    rt = eng.runtimes["AAA"]
    rt.today = [_bar(at(11, 26), 100.0), _bar(at(11, 27), 100.0, ticks=4)]   # 11:27 partial

    async def run():
        eng._on_gap(_one_minute_break(at(11, 27), clock[0]))
        assert rt.bar_holes == [(at(11, 27), at(11, 28))]
        assert eng.collector.gap_open_symbols == set()         # the single-bar rule still frees the scanner at once
        clock[0] = at(11, 28, 1)                               # 11:27 ended, Kite's candle not settled yet
        assert eng._run_minute_refills(clock[0]) == 0
        clock[0] = at(11, 29, 0)
        assert eng._run_minute_refills(clock[0]) == 1          # old code: no refill, the hole stayed all day
        await _drain(eng)
        assert eng._run_minute_refills(at(11, 40)) == 0        # once only

    asyncio.run(run())
    assert requested == [(at(11, 27), at(11, 27))]
    assert rt.bar_holes == []                                  # covers_from no longer stops at 11:28
    (_sym, rec), = merged
    assert [(b.ts_open, b.source) for b in rec.replace] == [(at(11, 27), "HIST")]   # labelled as Kite's
    assert rt.gap_bar5_open == at(11, 25)                      # the signal gate stays the single-bar rule's


def test_a_minute_the_stream_built_whole_is_never_overwritten(tmp_path):
    clock = [at(11, 27, 16)]

    async def fetch(_token, _symbol, start, end, _limiter):
        # Kite answers more than asked: its 11:26 differs from the complete stream bar; its 11:27 agrees
        return [_bar(at(11, 26), 150.0, "KITE"), _bar(at(11, 27), 100.0, "KITE")]
    eng, merged = _engine(tmp_path, clock, fetch)
    rt = eng.runtimes["AAA"]
    rt.today = [_bar(at(11, 26), 100.0), _bar(at(11, 27), 100.0)]

    async def run():
        eng._on_gap(_one_minute_break(at(11, 27), clock[0]))
        assert eng._run_minute_refills(at(11, 29)) == 1
        await _drain(eng)

    asyncio.run(run())
    (_sym, rec), = merged
    assert rec.replace == [] and rec.backfill == []            # 11:26 not judged; 11:27 agreed and is kept
    assert rt.bar_holes == []


def test_the_day_cap_holds_and_is_said_once(tmp_path, caplog):
    clock = [at(10, 0, 16)]
    requested = []

    async def fetch(_token, _symbol, start, end, _limiter):
        requested.append(start)
        return []
    eng, _merged = _engine(tmp_path, clock, fetch)
    breaks = service.MINUTE_REFILL_DAY_CAP + 3
    with caplog.at_level(logging.INFO, logger="collector.service"):
        for i in range(breaks):
            minute = at(10, 0) + timedelta(minutes=2 * i)
            clock[0] = minute + timedelta(seconds=16)
            eng._on_gap(_one_minute_break(minute, clock[0]))

    assert len(eng._minute_refills) == service.MINUTE_REFILL_DAY_CAP
    capped = [r for r in caplog.records if getattr(r, "log_event", None) == "gap_minute_refill_capped"]
    assert len(capped) == 1 and eng.minute_refill_counts["capped"] == 3

    async def run():
        now = at(11, 0)
        while eng._run_minute_refills(now):
            await _drain(eng)

    asyncio.run(run())
    assert len(requested) == service.MINUTE_REFILL_DAY_CAP


def test_off_session_nothing_is_queued_or_run(tmp_path):
    clock = [at(11, 27, 16)]
    requested = []

    async def fetch(_token, _symbol, start, end, _limiter):
        requested.append(start)
        return []
    eng, _merged = _engine(tmp_path, clock, fetch)
    eng._on_gap(_one_minute_break(at(11, 27), clock[0]))
    assert len(eng._minute_refills) == 1
    assert eng._run_minute_refills(at(15, 40)) == 0             # the session ended before it ran
    assert eng._run_minute_refills(at(11, 29) + timedelta(days=1)) == 0   # next day: dropped
    assert eng._minute_refills == []

    clock[0] = at(15, 40)                                       # a break reported after the session: never queued
    eng._on_gap(_one_minute_break(at(15, 39), clock[0]))
    assert eng._minute_refills == [] and requested == []


def test_a_failed_refill_is_one_plain_alert_line(tmp_path, caplog):
    clock = [at(11, 27, 16)]

    async def fetch(_token, _symbol, start, end, _limiter):
        raise TimeoutError("history read timed out")
    symbols = ("AAA", "BBB", "CCC")
    eng, merged = _engine(tmp_path, clock, fetch, symbols)

    async def run():
        eng._on_gap(_one_minute_break(at(11, 27), clock[0], symbols))
        assert eng._run_minute_refills(at(11, 29)) == 1
        await _drain(eng)

    with caplog.at_level(logging.INFO, logger="collector.service"):
        asyncio.run(run())
    assert merged == []
    assert all(rt.bar_holes == [(at(11, 27), at(11, 28))] for rt in eng.runtimes.values())   # still marked missing
    events = [getattr(r, "log_event", None) for r in caplog.records]
    assert "backfill_failed" not in events                      # never one line per symbol
    failed = [r for r in caplog.records if getattr(r, "log_event", None) == "gap_minute_refill_failed"]
    assert len(failed) == 1
    fields = failed[0].log_fields
    assert fields["failed"] == 3 and fields["error"] == "TimeoutError"
    assert owner_level(failed[0].levelno, event="gap_minute_refill_failed", fields=fields) == ALERT
    line = sentence("gap_minute_refill_failed", "gap_minute_refill_failed", fields)
    assert line.startswith("Market data minute 11:27 could not be refilled from Kite for 3 of 3 symbols") and "{" not in line
    assert eng._run_minute_refills(at(11, 40)) == 0             # one pass: no retry storm
