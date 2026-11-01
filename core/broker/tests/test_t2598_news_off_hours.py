"""T-2598 (live 1 Nov 2026, Sunday): broker /news p95 962 ms, p50 145 ms over 40 reads in 24 h; timed live, the first
read after a 17-minute quiet spell took 1075 ms and the next nine 8-12 ms.

Root cause: the AIAD news page was served from the stale-while-revalidate cache only up to PAGE_STALE_SECONDS (900 s)
old. Off-market nobody reads that often (the half-hourly perf probe, an occasional News view), so nearly every read
waited for AIAD's answer. Now the one time-aware rule (market_state_service.stale_limit, as /session/today T-2298)
decides: outside the watched hours the last page is served at once with AIAD's own freshness label while one
background read replaces it; inside them (and on an unverified day) the 900 s rule stays.

Fixed IST clock, SIMULATED AIAD page, no network, no timing assertion: while ``gate`` is cleared an AIAD read waits for
it (up to GATE_WAIT) before it counts, so a read that asked AIAD itself shows up as a counted read the moment it
returns. Old code: the off-hours read asked AIAD while it waited (2 reads at its return)."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

from src.services import ai_gateway, market_state_service as ms, news_reader
from tests.test_t1159_news_aiad_adapter import FIXTURE, FakeResponse, _aiad_not_marked_down, stored  # noqa: F401

IST = timezone(timedelta(hours=5, minutes=30))
SUN = datetime(2026, 11, 1, 11, 0, tzinfo=IST)           # weekend (the live measurement)
THU_LATE = datetime(2026, 10, 29, 21, 0, tzinfo=IST)     # trading day, after the F&O close
FRI_SESSION = datetime(2026, 10, 30, 11, 0, tzinfo=IST)  # inside the session
GATE_WAIT = 2.0


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _patch(monkeypatch, now_ist):
    page = json.loads(FIXTURE.read_text(encoding="utf-8"))
    calls: list[str] = []
    gate = threading.Event()
    gate.set()

    def request(method, path, *, timeout=10.0, **kw):
        gate.wait(GATE_WAIT)
        calls.append(path)
        return FakeResponse(200, page)

    clock = Clock()
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    monkeypatch.setattr(ms, "ist_now", lambda now=None: now_ist)
    monkeypatch.setattr(news_reader._PAGES, "_clock", clock)   # the module's own cache and window, on a pinned clock
    news_reader._PAGES.clear()
    return page, calls, clock, gate


def _join_refresh():
    for thread in threading.enumerate():
        if thread.name == "swr-aiad-news":
            thread.join(5)


def _read():
    return news_reader.list_news("ALL", False, True, 1, 0, 20, False)


def test_off_hours_a_news_read_after_a_quiet_spell_serves_the_last_page_at_once(monkeypatch, stored):  # noqa: F811
    for now_ist in (SUN, THU_LATE):
        page, calls, clock, gate = _patch(monkeypatch, now_ist)
        first = _read()
        asked = len(calls)
        assert asked >= 1
        clock.t += 30 * 60   # the next probe, half an hour later; nobody read in between
        gate.clear()
        second = _read()
        assert len(calls) == asked, f"{now_ist:%a %H:%M}: the read asked the AI service again while it waited"
        assert second["items"] == first["items"]
        assert second["freshness"]["asOf"] == page["fetched_at"]   # labelled with AIAD's own fetch time
        gate.set()
        _join_refresh()
        assert len(calls) == 2 * asked                              # one background read per page replaced it


def test_in_session_a_page_older_than_the_stale_window_still_waits_for_aiad(monkeypatch, stored):  # noqa: F811
    _page, calls, clock, _gate = _patch(monkeypatch, FRI_SESSION)
    _read()
    asked = len(calls)
    clock.t += news_reader.PAGE_STALE_SECONDS + 1
    _read()
    assert len(calls) == 2 * asked   # read while the caller waited: in session no page older than one AIAD run is served


def test_an_unverified_day_keeps_the_stale_window(monkeypatch, stored):  # noqa: F811
    monkeypatch.setattr(ms, "is_trading_day", lambda day: None)
    _page, calls, clock, _gate = _patch(monkeypatch, SUN)
    _read()
    asked = len(calls)
    clock.t += news_reader.PAGE_STALE_SECONDS + 1
    _read()
    assert len(calls) == 2 * asked
