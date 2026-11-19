"""T-1675 (24 Oct 2026, dev perf capture: Dashboard candles/history 1.1-2.4 s; warm 0.15-0.74 s alone, cold 1.5 s).

Root cause (measured live 24 Oct, Saturday, read-only): (1) every chart read asked market_data for the tail again
although the market was closed and the last session's candles were final (insight's history route p50 0.45 s);
(2) the first read after a restart parsed the 11 MB NIFTY file ON the event loop, so every other server read
(session/today, news, quotes) waited behind it. Now a closed market's tail, once read after the close, is served from
the cache; parsing and indicator work run off the loop; the Dashboard's files are parsed at start in the background.
Every candle is SIMULATED; no Kite, no network. Session times come from core/config/session_schedule.yaml."""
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


IST = timezone(timedelta(hours=5, minutes=30))
FRI_CLOSE = datetime(2026, 10, 23, 15, 40, tzinfo=IST)    # the F&O close of the schedule (CAS era)
SETTLE = timedelta(seconds=300)                            # shared.session.BAR_SETTLE_SECONDS (market_data's TTL)
# Review 24 Oct: the same fixed clocks as core/market_data/tests/test_t1690_quiet_market_serve.py QUIET_CLOCKS; both
# callers use the one rule shared.session.quiet_since (old server copy: the spell ended at 09:15, not the 09:00 pre-open).
QUIET_CLOCKS = [
    (datetime(2026, 10, 26, 9, 5, tzinfo=IST), None),               # Mon CM pre-open: quotes move from 09:00
    (datetime(2026, 10, 26, 8, 59, tzinfo=IST), FRI_CLOSE),         # Mon before the pre-open
    (datetime(2026, 10, 23, 15, 0, tzinfo=IST), None),              # Fri session
    (datetime(2026, 10, 23, 15, 55, tzinfo=IST), FRI_CLOSE),        # Fri CM post-close session (F&O closed 15:40)
    (datetime(2026, 10, 24, 12, 0, tzinfo=IST), FRI_CLOSE),         # weekend
    (datetime(2026, 10, 20, 12, 0, tzinfo=IST), datetime(2026, 10, 19, 15, 40, tzinfo=IST)),  # Tue 20 Oct holiday
    (datetime(2027, 1, 4, 12, 0, tzinfo=IST), None),                # unknown day (no verified 2027 calendar)
    (datetime(2027, 1, 2, 12, 0, tzinfo=IST), None),                # weekend after an unknown weekday: fail closed
]


@pytest.mark.parametrize("now, quiet", QUIET_CLOCKS)
def test_bars_final_at_uses_the_one_quiet_rule_on_the_shared_clocks(now, quiet):
    assert ms.bars_final_at(now) == (quiet + SETTLE if quiet else None)
    assert not hasattr(ms, "last_close_while_closed")     # the server's own copy is gone


def test_an_intraday_tail_settles_only_after_the_settle_window():
    """Old code: a read at 15:40:03 was final at once, freezing the 15:39 1m / 15:35 5m bar until Monday."""
    for fetched in (FRI_CLOSE + timedelta(seconds=3), FRI_CLOSE + timedelta(seconds=299)):
        assert not svc.tail_is_final(fetched, SATURDAY, "5minute")
    # T-4169: settled bars of the evening are still provisional (Kite's pre-auction close) until the next morning's settle
    assert not svc.tail_is_final(FRI_CLOSE + timedelta(seconds=301), SATURDAY, "minute")
    assert svc.tail_is_final(datetime(2026, 10, 24, 8, 10, tzinfo=IST), SATURDAY, "minute")


def test_a_day_bar_settles_only_after_the_cm_post_close_session():
    """The CM post-close session (15:50-16:00 in the schedule) changes the day volume: a day candle read before its end
    (+ the settle) is not final; old code: final from 15:40."""
    post_close_end = datetime(2026, 10, 23, 16, 0, tzinfo=IST)
    assert ms.bars_final_at(SATURDAY, day_bars=True) == post_close_end + SETTLE
    assert not svc.tail_is_final(FRI_CLOSE + timedelta(seconds=301), SATURDAY, "day")
    assert not svc.tail_is_final(post_close_end - timedelta(seconds=1), SATURDAY, "day")
    assert not svc.tail_is_final(post_close_end + SETTLE, SATURDAY, "day")   # T-4169: the evening's day candle is provisional
    assert svc.tail_is_final(datetime(2026, 10, 24, 8, 10, tzinfo=IST), SATURDAY, "day")


def test_a_tail_read_just_after_the_close_is_read_again_later(tmp_path):
    """A chart read at 15:40:03 (inside the settle window) must not freeze the tail: Saturday's read asks again."""
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    _read(tmp_path, gateway, FRI_CLOSE + timedelta(seconds=3))
    asked = gateway.calls
    assert asked >= 1
    _read(tmp_path, gateway, SATURDAY)
    assert gateway.calls > asked


def test_a_closed_market_tail_read_after_the_close_is_not_asked_again(tmp_path):
    gateway = Gateway(_seed(tmp_path))
    _seed_day(tmp_path)
    first = _read(tmp_path, gateway, SATURDAY)
    asked = gateway.calls
    assert asked >= 1                                         # the first read after a restart reads the tail once
    for _ in range(3):
        again = _read(tmp_path, gateway, SATURDAY)
    assert gateway.calls == asked, "a closed market's final tail was asked of market_data again (old: every read)"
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
