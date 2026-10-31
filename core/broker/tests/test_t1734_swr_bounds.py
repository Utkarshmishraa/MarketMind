"""T-1734 (independent review 24 Oct 2026, nit 8): the one stale-while-revalidate cache must stay bounded.

Root cause: SWRCache dropped the oldest-INSERTED key when full (a key read on every page view was evicted before a
one-off key), and its per-key load locks were never removed, so keys built from query parameters grew the lock table
without limit. Now a read marks its key most recently used and a key lock exists only while a load for it is in flight.
Both tests fail on the old code. No network, no sleeps: the loads are instant and the clock is fake."""
from __future__ import annotations

import threading

from src.core.swr import SWRCache, SafeReason
from src.services.news_reader import _NoPage


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_a_full_cache_drops_the_least_recently_used_key_not_the_oldest_inserted():
    calls = []
    cache = SWRCache("t-lru", lambda key: calls.append(key) or key, fresh_seconds=10, stale_seconds=60, max_keys=2,
                     clock=Clock())
    cache.get("hot")
    cache.get("cold")
    cache.get("hot")            # fresh hit: "hot" is now the most recently used
    cache.get("new")            # full: "cold" goes, not "hot"
    assert cache.peek("hot") is not None and cache.peek("new") is not None and cache.peek("cold") is None
    cache.get("hot")
    assert calls == ["hot", "cold", "new"]


def test_key_locks_are_removed_once_no_load_for_that_key_is_in_flight():
    clock = Clock()
    cache = SWRCache("t-locks", lambda key: key, fresh_seconds=10, stale_seconds=60, max_keys=4, clock=clock)
    for n in range(200):        # e.g. one key per distinct query string
        cache.get(f"q{n}")
    assert cache._key_locks == {}
    clock.t += 11               # stale: served at once, one background refresh per key
    cache.get("q199")
    for thread in threading.enumerate():
        if thread.name == "swr-t-locks":
            thread.join(5)
    assert cache._key_locks == {}


def test_concurrent_cold_callers_still_share_one_load_with_counted_key_locks():
    calls, started, release = [], threading.Event(), threading.Event()

    def load(key):
        calls.append(key)
        started.set()
        release.wait(5)
        return len(calls)
    cache = SWRCache("t-share", load, fresh_seconds=10, stale_seconds=60, clock=Clock())
    out = []
    threads = [threading.Thread(target=lambda: out.append(cache.get("k").value)) for _ in range(4)]
    for t in threads:
        t.start()
    assert started.wait(5)      # the first caller is inside the load; the others queue on its key lock
    release.set()
    for t in threads:
        t.join(5)
    assert out == [1, 1, 1, 1] and calls == ["k"] and cache._key_locks == {}


def test_refresh_logs_only_a_declared_safe_reason(caplog):
    cache = SWRCache("t-safe-reason", lambda key: None, fresh_seconds=10, stale_seconds=60)
    cache._load = lambda key: (_ for _ in ()).throw(_NoPage("remote text must not enter logs"))

    cache._refresh("k")

    assert "error=AI news page unavailable" in caplog.text
    assert "remote text must not enter logs" not in caplog.text


def test_refresh_never_formats_an_arbitrary_exception(caplog):
    class PrivateFailure(Exception):
        def __str__(self):
            raise AssertionError("arbitrary exception text must not be formatted")

    cache = SWRCache("t-unsafe-reason", lambda key: None, fresh_seconds=10, stale_seconds=60)
    cache._load = lambda key: (_ for _ in ()).throw(PrivateFailure())

    cache._refresh("k")

    assert "error=PrivateFailure" in caplog.text


def test_refresh_logs_safe_reason_declared_by_exception_type(caplog):
    class AIADUnavailable(SafeReason):
        safe_reason = "AI service down"

    cache = SWRCache("t-explicit-reason", lambda key: None, fresh_seconds=10, stale_seconds=60)
    cache._load = lambda key: (_ for _ in ()).throw(AIADUnavailable())

    cache._refresh("k")

    assert "error=AI service down" in caplog.text


def test_refresh_falls_back_to_exception_class_when_safe_reason_is_not_declared(caplog):
    cache = SWRCache("t-empty-reason", lambda key: None, fresh_seconds=10, stale_seconds=60)
    cache._load = lambda key: (_ for _ in ()).throw(SafeReason())

    cache._refresh("k")

    assert "error=SafeReason" in caplog.text
