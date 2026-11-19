"""T-4029 (live 19 Nov 2026 13:04, build a85f0aa3: /api/ideas/mood/indices p95 1,064 ms over 197 reads, budget 500 ms): no line
said WHY a read of the every-index mood waited for the build instead of being served the kept list. Now a read that waited
0.5 s or more logs one line with the reason: no list kept yet, the day or the session state changed, the kept list too old
to serve, or a part of it out of date. Fixture inputs and a fixed clock; fails on the old code (no such line)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from ideas import clock as clk
from ideas.clock import IST
from ideas.tests.test_mood_service import MON_LIVE, service
from ideas.tests.test_t4029_mood_indices_kept import _hold_index_list, _yield

AT = datetime(2026, 11, 16, 10, 20, tzinfo=IST)   # a Monday session


def _lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if "mood_indices_waited" in r.getMessage()]


def test_a_cold_read_and_a_read_after_the_kept_list_aged_out_say_why_they_waited(tmp_path, caplog):
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT)

    async def waited_read(seconds):
        gate, _calls = _hold_index_list(svc)
        read = asyncio.ensure_future(svc.all_indices())
        await _yield()
        assert not read.done()
        clock.advance(seconds)       # the build takes this long
        gate.set()
        return await read
    with clk.use(clock), caplog.at_level(logging.WARNING, logger="ideas.mood.service"):
        asyncio.run(waited_read(2.0))
        assert _lines(caplog) == ["mood_indices_waited waited_s=2.00 reason=no list was kept yet (first read after a start)"]
        clock.advance(500)           # far past the 180 s the kept list may be served stale
        asyncio.run(waited_read(1.5))
        assert _lines(caplog)[-1] == "mood_indices_waited waited_s=1.50 reason=the kept list was too old to serve"
        assert len(_lines(caplog)) == 2


def test_a_quick_read_logs_nothing(tmp_path, caplog):
    svc = service(tmp_path, MON_LIVE)
    with clk.use(clk.ManualClock(AT)), caplog.at_level(logging.WARNING, logger="ideas.mood.service"):
        asyncio.run(svc.all_indices())      # a cold build that took no time at all
    assert _lines(caplog) == []


def test_a_stocks_read_that_waited_for_stock_moods_says_how_many(tmp_path, caplog):
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT)
    real = svc._build_stocks

    async def slow_build(symbols):
        clock.advance(1.2)               # the build takes this long
        await real(symbols)
    svc._build_stocks = slow_build
    with clk.use(clock), caplog.at_level(logging.WARNING, logger="ideas.mood.service"):
        asyncio.run(svc.stocks(["INFY", "TCS"]))
    said = [r.getMessage() for r in caplog.records if "mood_stocks_waited" in r.getMessage()]
    assert said == ["mood_stocks_waited waited_s=1.20 built=2 asked=2"]


def test_the_lines_read_as_plain_sentences():
    from shared.observability.console_text import sentence
    assert sentence("mood_indices_waited waited_s=2.00 reason=the kept list was too old to serve") == (
        "Market mood: a read waited 2.00 s for every index mood to be built again (the kept list was too old to serve)")
    assert sentence("mood_stocks_waited waited_s=1.20 built=2 asked=5") == "Market mood: a read waited 1.20 s for 2 of 5 stock moods to be built"
