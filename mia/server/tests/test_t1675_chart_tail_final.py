"""T-1675 (24 Oct 2026, dev perf capture: Dashboard candles/history 1.1-2.4 s; warm 0.15-0.74 s alone, cold 1.5 s).

Root cause (measured live 24 Oct, Saturday, read-only): (1) every chart read asked insight_data for the tail again
although the market was closed and the last session's candles were final (insight's history route p50 0.45 s);
(2) the first read after a restart parsed the 11 MB NIFTY file ON the event loop, so every other server read
(session/today, news, quotes) waited behind it. Now a closed market's tail, once read after the close, is served from
the cache; parsing and indicator work run off the loop; the Dashboard's files are parsed at start in the background.
Every candle is SIMULATED; no Kite, no network. Session times come from mia/config/session_schedule.yaml."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from src.services import chart_history_service as svc
from src.services import market_state_service as ms
from tests.test_t1660_chart_history_read_budget import Gateway, _seed

SATURDAY = datetime(2026, 10, 24, 4, 0, tzinfo=timezone.utc)      # Sat 09:30 IST: closed
FRIDAY_SESSION = datetime(2026, 10, 23, 10, 5, tzinfo=timezone.utc)  # Fri 15:35 IST: open (F&O to 15:40)
FRIDAY_PRE_CLOSE = datetime(2026, 10, 23, 10, 0, tzinfo=timezone.utc)  # Fri 15:30 IST: open


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()
    yield
    svc._PARSED.clear()
    svc._TAIL_FETCHED.clear()


def _seed_day(base):
    """SIMULATED day candles for 420 calendar days to Fri 23 Oct (the levels' 400-day window has no head gap)."""
    rows, day = [], datetime(2026, 10, 23).date()
    for _ in range(420):
        if day.weekday() < 5:
            rows.append({"date": day.isoformat(), "open": 25000.0, "high": 25010.0, "low": 24990.0, "close": 25005.0,
                         "volume": 0})
        day -= timedelta(days=1)
    svc.cache_path("NIFTY", "day", base).write_text(json.dumps(rows[::-1]), encoding="utf-8")


def _read(base, gateway, now):
    return asyncio.run(svc.chart_history("NIFTY", "5minute", "1D", now=now, client_factory=lambda: gateway, cache_base=base))


def test_last_close_is_known_only_while_the_market_is_closed():
    friday_close = datetime(2026, 10, 23, 10, 10, tzinfo=timezone.utc)   # 15:40 IST, the F&O close of the schedule
    assert ms.last_close_while_closed(SATURDAY) == friday_close
    assert ms.last_close_while_closed(FRIDAY_SESSION) is None
    monday_pre_open = datetime(2026, 10, 26, 3, 0, tzinfo=timezone.utc)   # Mon 08:30 IST
    assert ms.last_close_while_closed(monday_pre_open) == friday_close


def test_a_closed_market_tail_read_after_the_close_is_not_asked_again(tmp_path):
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    first = _read(tmp_path, gateway, SATURDAY)
    asked = gateway.calls
    assert asked >= 1                                         # the first read after a restart reads the tail once
    for _ in range(3):
        again = _read(tmp_path, gateway, SATURDAY)
    assert gateway.calls == asked, "a closed market's final tail was asked of insight_data again (old: every read)"
    assert again["candles"] == first["candles"] and again["source"] == "cache" and not again["partial"]


def test_a_tail_read_before_the_close_is_read_again_after_it(tmp_path):
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    _read(tmp_path, gateway, FRIDAY_PRE_CLOSE)                # 15:30: before the close, a candle may still form
    asked = gateway.calls
    assert asked >= 1
    _read(tmp_path, gateway, SATURDAY)
    assert gateway.calls > asked


def test_while_the_market_is_open_every_read_still_reads_the_tail(tmp_path):
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    _read(tmp_path, gateway, FRIDAY_SESSION)
    asked = gateway.calls
    assert asked >= 1
    _read(tmp_path, gateway, FRIDAY_SESSION)
    assert gateway.calls > asked


def test_a_cold_parse_does_not_hold_the_event_loop(tmp_path, monkeypatch):
    """Old code: load_cache ran on the loop, so a 0.3 s parse stalled every other coroutine for 0.3 s."""
    gateway = Gateway(_seed(tmp_path, sessions=5))
    real = svc._normalise_cached

    def slow(rows, interval):
        time.sleep(0.3)
        return real(rows, interval)
    monkeypatch.setattr(svc, "_normalise_cached", slow)

    async def run():
        lags = []

        async def ticker():
            for _ in range(30):
                t = time.perf_counter()
                await asyncio.sleep(0.01)
                lags.append(time.perf_counter() - t)
        tick = asyncio.create_task(ticker())
        await asyncio.sleep(0)   # the ticker is waiting on its first 10 ms sleep before the read starts
        await svc.chart_history("NIFTY", "5minute", "1D", now=SATURDAY, client_factory=lambda: gateway, cache_base=tmp_path)
        await tick
        return max(lags)
    worst = asyncio.run(run())
    assert worst < 0.2, f"the event loop stalled {worst:.2f} s during a chart read"


def test_the_dashboard_files_are_parsed_at_start_in_the_background(tmp_path):
    _seed(tmp_path)
    thread = svc.warm_parsed_caches((("NIFTY", "5minute"),), base=tmp_path)
    thread.join(10)
    assert str(svc.cache_path("NIFTY", "5minute", tmp_path)) in svc._PARSED
