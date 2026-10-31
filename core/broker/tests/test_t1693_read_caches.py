"""T-1693 / T-1689 / T-1674 (24 Oct 2026, dev perf capture): /session/today 0.46-0.55 s and /news 0.13-0.55 s per read.

Root cause (measured live 24 Oct, Saturday, read-only): AIAD's status answer takes ~0.41 s and was cached 20 s, the Session
checks 15 s, so most Dashboard views waited for AIAD again; /news asked AIAD for the same page on every read. Now the
one stale-while-revalidate cache (src/core/swr.py) serves a recent answer at once while ONE background read replaces it,
labelled with when it was measured. These tests fail on the old code (the stale reads waited / AIAD was asked per read).
No network: every AIAD answer is SIMULATED."""
from __future__ import annotations

import json
import threading
import time

import pytest

from src.core.swr import SWRCache
from src.services import ai_gateway, news_reader
from tests.test_t1159_news_aiad_adapter import FIXTURE, FakeResponse, _aiad_not_marked_down, stored  # noqa: F401

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

SLOW = 0.3


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _join(name):
    for thread in threading.enumerate():
        if thread.name == f"swr-{name}":
            thread.join(5)


def _slow_counter(calls, value=lambda n: n):
    def load(key):
        calls.append(key)
        time.sleep(SLOW)
        return value(len(calls))
    return load


# ---- the one cache ----

def test_fresh_value_is_reused_and_a_stale_one_is_served_at_once_with_one_background_refresh():
    calls, clock = [], Clock()
    cache = SWRCache("t-swr", _slow_counter(calls), fresh_seconds=10, stale_seconds=60, clock=clock)
    first = cache.get("k")
    assert first.value == 1 and cache.get("k") is first
    clock.t += 11
    started = time.monotonic()
    served = [cache.get("k") for _ in range(5)]
    assert time.monotonic() - started < SLOW / 2
    assert all(e.value == 1 and e.measured_at == first.measured_at for e in served)
    _join("t-swr")
    assert len(calls) == 2 and cache.get("k").value == 2


def test_too_old_or_missing_values_are_loaded_once_while_concurrent_callers_wait_for_the_same_load():
    calls, clock = [], Clock()
    cache = SWRCache("t-cold", _slow_counter(calls), fresh_seconds=10, stale_seconds=60, clock=clock)
    out = []
    threads = [threading.Thread(target=lambda: out.append(cache.get("k").value)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert out == [1, 1, 1, 1] and len(calls) == 1
    clock.t += 61
    assert cache.get("k").value == 2 and len(calls) == 2


def test_a_failed_load_is_not_cached_and_a_failed_refresh_keeps_the_served_value():
    clock, state = Clock(), {"fail": True}

    def load(_key):
        if state["fail"]:
            raise RuntimeError("source down")
        return "ok"
    cache = SWRCache("t-fail", load, fresh_seconds=10, stale_seconds=60, clock=clock)
    with pytest.raises(RuntimeError):
        cache.get()
    state["fail"] = False
    assert cache.get().value == "ok"
    state["fail"] = True
    clock.t += 11
    assert cache.get().value == "ok"
    _join("t-fail")
    assert cache.get().value == "ok"


# ---- AIAD status (the Session checks and /ai/status read it) ----

def test_aiad_status_after_its_ttl_is_served_without_waiting_for_aiad(monkeypatch):
    calls, clock = [], Clock()

    def request(method, path, **_kw):
        calls.append(path)
        time.sleep(SLOW)
        return FakeResponse(200, {"capabilities": ["text/generate"]})

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    monkeypatch.setattr(ai_gateway, "_status", SWRCache("aiad-status", ai_gateway._read_status, ai_gateway._STATUS_TTL,
                                                        ai_gateway.STATUS_STALE_SECONDS, clock=clock))
    assert ai_gateway.status()["available"] is True
    clock.t += ai_gateway._STATUS_TTL + 1
    started = time.monotonic()
    assert ai_gateway.status()["available"] is True
    assert time.monotonic() - started < SLOW / 2, "a status read after 20 s waited for AI service (old: every 20 s)"
    _join("aiad-status")
    assert calls == ["/v1/intelligence/status"] * 2


# ---- /news ----

def _aiad_page(monkeypatch):
    page = json.loads(FIXTURE.read_text(encoding="utf-8"))
    calls = []

    def request(method, path, *, timeout=10.0, **kw):
        calls.append(path)
        time.sleep(SLOW)
        return FakeResponse(200, page)

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    return page, calls


def test_news_pages_are_reused_and_keep_aiads_own_freshness(monkeypatch, stored):
    page, calls = _aiad_page(monkeypatch)
    first = news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    started = time.monotonic()
    again = news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    assert time.monotonic() - started < SLOW / 2 and len(calls) == 1, "the same page was asked of AI service again"
    assert again["items"] == first["items"] and again["freshness"]["asOf"] == page["fetched_at"]
    other = news_reader.list_news("IN", True, True, 2, 0, 20, False)   # another query is its own page
    assert len(calls) == 2 and other["freshness"]["status"] == "OK"


def test_a_stale_news_page_is_served_at_once_while_aiad_is_read_again_in_the_background(monkeypatch, stored):
    _page, calls = _aiad_page(monkeypatch)
    clock = Clock()
    monkeypatch.setattr(news_reader, "_PAGES", SWRCache("aiad-news", news_reader._load_page, news_reader.PAGE_FRESH_SECONDS,
                                                        news_reader.PAGE_STALE_SECONDS, clock=clock))
    news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    clock.t += news_reader.PAGE_FRESH_SECONDS + 1
    started = time.monotonic()
    out = news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    assert time.monotonic() - started < SLOW / 2 and out["items"]
    _join("aiad-news")
    assert len(calls) == 2


def test_a_reused_news_page_is_not_changed_by_a_caller_that_extends_it(monkeypatch, stored):
    _aiad_page(monkeypatch)
    first = news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    first["items"].append({"id": "added-by-caller"})
    again = news_reader.list_news("ALL", False, True, 1, 0, 20, False)
    assert all(i.get("id") != "added-by-caller" for i in again["items"])
