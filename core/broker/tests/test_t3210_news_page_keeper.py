"""T-3210 / T-3292 (perf probe 7-11 Nov 2026: the News read 0.5-1.1 s in session, 21-70 ms off-market).

Root cause: inside the watched hours an AIAD news page older than PAGE_STALE_SECONDS (900 s) made its reader wait for
AIAD, and the News page's first read is two AIAD pages one after the other. Its readers come back after longer than that
(the two-hourly probe, the owner's News view now and then), so nearly every in-session read waited.

Now a keeper re-reads, inside the watched hours only, each page read in the last PAGE_KEEP_READ_WITHIN_SECONDS once it is
PAGE_KEEP_SECONDS old, ahead of the reads; a reader two hours later is served at once. Off the watched hours, a page not
read for hours and a long window are left alone. Fixed IST clock, SIMULATED AIAD page, no network; counted AIAD reads,
no timing assertion."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from src.services import ai_gateway, market_state_service as ms, news_reader
from tests.test_t1159_news_aiad_adapter import FIXTURE, FakeResponse, _aiad_not_marked_down, stored  # noqa: F401

IST = timezone(timedelta(hours=5, minutes=30))
FRI_SESSION = datetime(2026, 10, 30, 11, 0, tzinfo=IST)   # inside the watched hours of a trading day
SUN = datetime(2026, 11, 1, 11, 0, tzinfo=IST)            # weekend


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _patch(monkeypatch, now_ist):
    page = json.loads(FIXTURE.read_text(encoding="utf-8"))
    calls: list[tuple[str, int]] = []

    def request(method, path, *, params=None, timeout=10.0, **kw):
        calls.append((path, int((params or {}).get("window_hours") or 72)))
        return FakeResponse(200, page)

    clock = Clock()
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    monkeypatch.setattr(ms, "ist_now", lambda now=None: now_ist)
    monkeypatch.setattr(news_reader._PAGES, "_clock", clock)
    monkeypatch.setattr(news_reader, "_clock", clock)
    monkeypatch.setattr(news_reader, "_READ_AT", {})
    news_reader._PAGES.clear()
    return calls, clock


def _read(window_hours: int = 72):
    return news_reader.list_news("ALL", False, True, 1, 0, 20, False, window_hours=window_hours)


def _keeper_for(clock: Clock, seconds: float) -> int:
    """The keeper's passes over ``seconds`` (one per KEEPER_TICK_SECONDS); the AIAD reads they made."""
    made = 0
    for _ in range(int(seconds // news_reader.KEEPER_TICK_SECONDS)):
        clock.t += news_reader.KEEPER_TICK_SECONDS
        made += news_reader.keep_pages()
    return made


def test_in_session_the_kept_page_is_re_read_ahead_and_a_read_two_hours_later_asks_nothing(monkeypatch, stored):  # noqa: F811
    calls, clock = _patch(monkeypatch, FRI_SESSION)
    first = _read()
    assert len(calls) == 1
    made = _keeper_for(clock, 2 * 3600)          # the next probe, two hours later
    # one re-read per PAGE_KEEP_SECONDS, never one per tick
    assert made == len(calls) - 1 == int(2 * 3600 // news_reader.PAGE_KEEP_SECONDS)
    before = len(calls)
    second = _read()
    assert len(calls) == before, "the read asked the AI service itself (old code: it waited for that read)"
    assert second["items"] == first["items"]


def test_the_keeper_leaves_off_hours_unread_and_long_window_pages_alone(monkeypatch, stored):  # noqa: F811
    calls, clock = _patch(monkeypatch, SUN)
    _read()
    assert _keeper_for(clock, 3600) == 0 and len(calls) == 1          # off the watched hours: nothing re-read

    calls, clock = _patch(monkeypatch, FRI_SESSION)
    _read(window_hours=720)                                            # a 30-day group: costs AIAD seconds
    assert _keeper_for(clock, 3600) == 0 and len(calls) == 1

    calls, clock = _patch(monkeypatch, FRI_SESSION)
    _read()
    _keeper_for(clock, news_reader.PAGE_KEEP_READ_WITHIN_SECONDS)     # re-read while it is still being read ...
    asked = len(calls)
    assert asked > 1
    assert _keeper_for(clock, 3600) == 0 and len(calls) == asked       # ... and left alone once nobody reads it
