"""T-1928 (live 28-29 Oct: GET /zerodha/candles/history p95 2.0 s over the day, 673 ms over 15 min, while its p50 was
13-110 ms; the Charts page's slowest read, History p95 3.3 s in the browser).

Root causes, both failing on the old code:
1. In session every chart read asks market-data for the tail (the forming bar and the bars closed since the last
   read). The forming bar is never held there (insight_data/history_days.py: today's piece holds completed bars only),
   so every read waited for one Kite call queued behind the shared history limiter. Now the read waits for that top-up
   at most TAIL_WAIT_SECONDS; otherwise it answers with the closed bars it holds (a bar that was still forming when it
   was stored is left out, never shown with its old values), says ``tail_pending``, and the top-up finishes in the
   background for the next read (one per symbol and interval).
2. The day candles of the levels were read only after the chart's candles answered; both are read at once now.
Every candle is SIMULATED; no Kite, no network; a fixed clock."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from src.services import chart_history_service as svc
from tests.test_t1660_chart_history_read_budget import Gateway, _Resp, _seed
from tests.test_t1675_chart_tail_final import _seed_day

FIRST = datetime(2026, 10, 23, 9, 57, tzinfo=timezone.utc)   # Fri 15:27 IST, in session: the 15:25 bar is forming
LATER = datetime(2026, 10, 23, 10, 3, tzinfo=timezone.utc)   # Fri 15:33 IST: the 15:25 bar has closed since


def _reset():
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()
    svc._TAIL_STATE.clear()
    svc._READJUST_CHECKED.clear()
    svc._TAIL_TASKS.clear()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    _reset()
    yield
    _reset()


class SlowTail:
    """market-data while Kite queues: day candles answer at once, the chart's tail only when released."""

    def __init__(self, tail_row):
        self.tail_row, self.release, self.day_started, self.tail_calls = tail_row, asyncio.Event(), asyncio.Event(), 0

    async def get(self, url, headers=None, params=None):
        if url.endswith("/day"):
            self.day_started.set()
            return _Resp({"provider": "KITE", "candles": []})
        self.tail_calls += 1
        await self.release.wait()
        return _Resp({"provider": "KITE", "candles": [self.tail_row]})

    async def aclose(self):
        pass


def _read(base, gateway, now):
    return svc.chart_history("NIFTY", "5minute", "1D", now=now, client_factory=lambda: gateway, cache_base=base)


def test_a_queued_tail_never_holds_the_chart_read_and_finishes_for_the_next_one(tmp_path):
    last = _seed(tmp_path)
    _seed_day(tmp_path)

    async def scenario():
        await _read(tmp_path, Gateway(last), FIRST)             # in session: the tail is read, 15:25 still forming
        closed = list(last)
        closed[4] = closed[4] + 2.5                             # the 15:25 bar closed higher than it was at 15:27
        slow = SlowTail(closed)
        # old code: the read waits for the release, which never comes (wait_for raises TimeoutError)
        early = await asyncio.wait_for(_read(tmp_path, slow, LATER), timeout=2)
        assert not slow.release.is_set() and slow.tail_calls == 1   # answered while the tail was still queued
        assert early["tail_pending"] is True and not early["partial"]
        times = [c["date"][11:16] for c in early["candles"]]
        assert times[-1] == "15:20", "a bar stored while forming must not be shown as closed with its old values"
        again = await asyncio.wait_for(_read(tmp_path, slow, LATER), timeout=2)
        assert slow.tail_calls == 1, "a second read while the top-up is in flight asks Kite again"
        assert again["tail_pending"] is True
        slow.release.set()
        await asyncio.sleep(0.05)                               # the background top-up lands in the cache
        done = await _read(tmp_path, Gateway(closed), LATER)
        assert done["tail_pending"] is False
        assert done["candles"][-1]["date"][11:16] == "15:25" and done["candles"][-1]["close"] == closed[4]

    asyncio.run(scenario())


def test_the_level_day_candles_are_read_while_the_chart_candles_are_read(tmp_path):
    last = _seed(tmp_path)
    _seed_day(tmp_path)

    class DayFirst(SlowTail):
        async def get(self, url, headers=None, params=None):
            if url.endswith("/day"):
                return await super().get(url, headers, params)
            await asyncio.wait_for(self.day_started.wait(), timeout=1)   # old code: the day read starts only after this
            return _Resp({"provider": "KITE", "candles": [self.tail_row]})

    async def scenario():
        gateway = DayFirst(last)
        body = await asyncio.wait_for(_read(tmp_path, gateway, FIRST), timeout=3)
        assert gateway.day_started.is_set() and body["count"] > 0 and not body["partial"]

    asyncio.run(scenario())


def test_the_answer_names_its_steps(tmp_path):
    last = _seed(tmp_path)
    _seed_day(tmp_path)
    steps = svc.StepTimer()
    asyncio.run(svc.chart_history("NIFTY", "5minute", "1D", now=FIRST, client_factory=lambda: Gateway(last),
                                  cache_base=tmp_path, steps=steps))
    assert {"candles", "day_candles", "reads", "levels"} <= set(steps.steps)
    assert "candles;dur=" in steps.header()


class SlowDay:
    """market-data while Kite queues (live 29 Oct 09:42): the chart's tail answers at once, the levels' day candles
    only when released."""

    def __init__(self, tail_row):
        self.tail_row, self.release, self.day_calls = tail_row, asyncio.Event(), 0

    async def get(self, url, headers=None, params=None):
        if url.endswith("/day"):
            self.day_calls += 1
            await self.release.wait()
            return _Resp({"provider": "KITE", "candles": [["2026-10-23T00:00:00+0530", 25000, 25300, 24700, 25250, 0]]})
        return _Resp({"provider": "KITE", "candles": [self.tail_row]})

    async def aclose(self):
        pass


def _seed_levels_days(base):
    """SIMULATED day file to Fri 23 Oct: Thu 22 (complete) high 25100 / low 24800 / close 25050, and Fri 23 stored
    while it was still forming (high 25200)."""
    _seed_day(base)
    path = svc.cache_path("NIFTY", "day", base)
    rows = json.loads(path.read_text(encoding="utf-8"))
    rows[-2].update(high=25100.0, low=24800.0, close=25050.0)
    rows[-1].update(high=25200.0, low=24700.0)
    path.write_text(json.dumps(rows), encoding="utf-8")


def test_a_queued_day_candle_read_never_holds_the_chart_and_levels_use_complete_days_only(tmp_path):
    last = _seed(tmp_path)
    _seed_levels_days(tmp_path)

    async def scenario():
        slow = SlowDay(last)
        # old code: the levels' day read waits for Kite, which never answers here (wait_for raises TimeoutError)
        body = await asyncio.wait_for(_read(tmp_path, slow, FIRST), timeout=2)
        assert slow.day_calls == 1 and not slow.release.is_set()   # answered while the day top-up is still queued
        levels = body["levels"]
        assert (levels["prev_session"], levels["pdh"], levels["pdl"], levels["pdc"]) == (
            "2026-10-22", 25100.0, 24800.0, 25050.0)
        assert levels["high_20d"] == 25100.0, "today's forming day must never count as a complete day"
        again = await asyncio.wait_for(_read(tmp_path, slow, FIRST), timeout=2)
        assert slow.day_calls == 1, "one day top-up per symbol at a time"
        assert again["levels"]["pdh"] == 25100.0
        slow.release.set()
        await asyncio.sleep(0.05)                               # the background top-up lands in the day file
        stored = svc.load_cache("NIFTY", "day", tmp_path)
        assert stored[-1]["date"][:10] == "2026-10-23" and stored[-1]["high"] == 25300.0

    asyncio.run(scenario())


def test_complete_days_keeps_only_days_known_final():
    rows = [{"date": "2026-10-22", "high": 1.0}, {"date": "2026-10-23", "high": 2.0}]
    fri_session = datetime(2026, 10, 23, 9, 57, tzinfo=timezone.utc)     # Fri 15:27 IST: Fri is forming
    mon_open = datetime(2026, 10, 26, 4, 0, tzinfo=timezone.utc)         # Mon 09:30 IST
    after_close = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)     # Fri 17:30 IST: Fri's day candle is final
    assert svc.complete_days(rows, None, fri_session) == rows[:1]        # today's forming day left out
    assert svc.complete_days(rows, after_close, mon_open) == rows        # read after Fri became final
    # Fri stored while forming and not re-read since: Thu must not pass for Monday's previous day
    assert svc.complete_days(rows, fri_session, mon_open) == []
    assert svc.complete_days(rows, None, mon_open) == []
