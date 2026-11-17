"""T-3860: the first-bar read asks [open, open + 59 s], so Kite's settled first candle is found; a pass that settles nothing
is one WARN line with counts (it was an INFO line, and one "Warmup rest fetched ... candles 0" line per stock and try).
Live 16-17 Nov 2026: the read [09:15:00, 09:15:00] answered 0 candles on all 1,101 reads; 0 of 218 stocks settled.
SIMULATED history reads (a fake market-data that answers like the live reads did), fixed clock; no Kite, no network."""
import asyncio
import dataclasses
import logging
from datetime import timedelta

import httpx

from collector import first_bar, warmup
from collector.tests.test_service import at
from collector.tests.test_t3593_first_bar import KITE, OPEN, _pass, _rig


def _kite_rule(candles):
    """Answers like the live history reads: nothing for a window with from == to, else every candle whose open lies in
    [from, to]."""
    calls = []

    async def fetch(token, symbol, start, end, limiter, caller=None, log_each=True):
        calls.append((start, end, log_each))
        if start == end:
            return []
        return [b for b in candles if start <= b.ts_open <= end]
    return fetch, calls


def test_the_first_bar_read_finds_kites_candle_on_the_first_pass(tmp_path):
    clock = [at(9, 21, 5)]
    eng, _rt, _calls, built = _rig(tmp_path, clock, [])
    later = dataclasses.replace(KITE, ts_open=OPEN + timedelta(minutes=1), l=50.0)   # the next minute: never read
    eng._fetch, calls = _kite_rule([KITE, later])
    asyncio.run(_pass(eng, clock[0]))
    rec = eng.first_bar_record("AAA")
    assert rec["state"] == "SETTLED" and rec["basis"] == first_bar.SETTLED      # old code: PROVISIONAL, attempts 1
    assert calls == [(OPEN, OPEN + timedelta(seconds=59), False)]               # one minute, no line per read
    assert built[0][0].l == 99.2 and all(b.l != 50.0 for b in built[0])


def test_the_read_window_is_inside_the_first_minute():
    start, end = first_bar.read_window(OPEN)
    assert start == OPEN and OPEN < end < OPEN + timedelta(minutes=1)


def test_a_pass_that_settles_nothing_is_one_warn_line_with_counts(tmp_path, caplog):
    clock = [at(9, 21, 5)]
    eng, _rt, _calls, _built = _rig(tmp_path, clock, [])
    eng._fetch, _ = _kite_rule([])                                              # Kite has no candle yet
    with caplog.at_level(logging.INFO, logger="collector"):
        asyncio.run(_pass(eng, clock[0]))
    lines = [r for r in caplog.records if getattr(r, "log_event", "").startswith("first_bar")]
    assert [(r.levelno, r.log_event) for r in lines] == [(logging.WARNING, "first_bar_not_settled")]   # old: INFO
    fields = lines[0].log_fields
    assert fields["stocks_still_provisional"] == 1 and fields["of"] == 1 and fields["settled"] == 0
    assert fields["no_kite_candle"] == 1 and fields["read_failed"] == 0 and fields["provisional_all_day"] == 0
    assert fields["retry_in_s"] == int(first_bar.RETRY_S)


def test_a_pass_stopped_by_a_refused_kite_session_counts_the_stocks_not_tried_and_says_why(tmp_path, caplog):
    """Review 17 Nov: the pass stops at the first refused read; the stocks after it were left out of the count."""
    from collector import service
    clock = [at(9, 21, 5)]
    eng, _rt, _calls, _built = _rig(tmp_path, clock, [])
    other = service.SymbolRuntime("BBB", 22, "STOCK", False)
    other.stack, other.scan = object(), None
    eng.runtimes["BBB"] = other

    async def refused(token, symbol, start, end, limiter, caller=None, log_each=True):
        raise warmup.HistoricalFetchError(f"{symbol}: HTTP 403", 403)
    eng._fetch = refused
    with caplog.at_level(logging.INFO, logger="collector"):
        asyncio.run(_pass(eng, clock[0]))
    (line,) = [r for r in caplog.records if getattr(r, "log_event", "").startswith("first_bar")]
    fields = line.log_fields
    assert line.levelno == logging.WARNING
    assert fields["stocks_still_provisional"] == 2 and fields["not_tried"] == 1    # old head: 1, and no not_tried
    assert fields["session_invalid"] is True and fields["reasons"] == "history read failed 1"


def test_a_full_pass_stays_one_info_line(tmp_path, caplog):
    clock = [at(9, 21, 5)]
    eng, _rt, _calls, _built = _rig(tmp_path, clock, [])
    eng._fetch, _ = _kite_rule([KITE])
    with caplog.at_level(logging.INFO, logger="collector"):
        asyncio.run(_pass(eng, clock[0]))
    lines = [r for r in caplog.records if getattr(r, "log_event", "").startswith("first_bar")]
    assert [(r.levelno, r.log_event, r.log_fields["settled"]) for r in lines] == [(logging.INFO, "first_bar_settled", 1)]


def test_the_history_read_can_leave_out_its_per_read_line(caplog):
    def answer(_request):
        return httpx.Response(200, json={"provider": "KITE", "candles": [["2026-11-17T09:15:00+0530", 1, 1, 1, 1, 9]]})

    async def read(log_each):
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            return await warmup.fetch_today_minutes(client, "http://market-data:8004", "", 11, "AAA", OPEN,
                                                    OPEN + timedelta(seconds=59), None, log_each=log_each)
    with caplog.at_level(logging.INFO, logger="collector"):
        assert len(asyncio.run(read(False))) == 1
        quiet = [r for r in caplog.records if getattr(r, "log_event", "") == "warmup_rest_fetched"]
        asyncio.run(read(True))
    assert quiet == [] and [getattr(r, "log_event", "") for r in caplog.records].count("warmup_rest_fetched") == 1
