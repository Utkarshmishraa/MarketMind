"""T-4147 (19 Nov 2026 triage): trades/strategies.py ideas_feed kept ONE answer and wiped it for every new question, so the
strategies, workbench and portfolio reads (each asking for its own symbols and horizon) threw each other's answer away and
each asked ideas again within the same minute. Now one entry per question still inside its reuse time, as the workbench's
event read (T-4219). Fails on the old code: the third call below asked ideas again. A feed double on httpx.get; no network."""
from __future__ import annotations

from datetime import date, datetime

import httpx

from shared.contracts import forward_events as fe
from trades import strategies

NOW = datetime(2026, 11, 19, 10, 0, tzinfo=strategies.shared.session.IST)


class _Answer:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


def _install(monkeypatch, clock):
    asked = []

    def get(url, params=None, timeout=None):
        asked.append(params["symbols"])
        return _Answer(fe.feed([], [], as_of=NOW.isoformat(), until=None))
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr("time.monotonic", lambda: clock["now"])
    strategies._FEED_CACHE.clear()
    return asked


def test_two_questions_alternating_in_one_minute_are_each_asked_once(monkeypatch):
    clock = {"now": 1000.0}
    asked = _install(monkeypatch, clock)
    until = date(2026, 11, 24)
    strategies.ideas_feed(["SBIN"], until, [], NOW)
    strategies.ideas_feed(["NIFTY"], date(2027, 2, 23), [], NOW)
    clock["now"] += 20
    strategies.ideas_feed(["SBIN"], until, [], NOW)
    strategies.ideas_feed(["NIFTY"], date(2027, 2, 23), [], NOW)
    assert asked == ["SBIN", "NIFTY"], "old: each new question wiped the other's answer"


def test_an_answer_older_than_its_reuse_time_is_asked_again_and_dropped(monkeypatch):
    clock = {"now": 1000.0}
    asked = _install(monkeypatch, clock)
    until = date(2026, 11, 24)
    strategies.ideas_feed(["SBIN"], until, [], NOW)
    clock["now"] += strategies.FEED_REUSE_S + 1
    strategies.ideas_feed(["NIFTY"], until, [], NOW)
    assert len(strategies._FEED_CACHE) == 1, "the first question's answer is past its reuse time: dropped"
    strategies.ideas_feed(["SBIN"], until, [], NOW)
    assert asked == ["SBIN", "NIFTY", "SBIN"]
