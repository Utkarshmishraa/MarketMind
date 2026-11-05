"""T-2941 / T-2963 (5 Nov: observed-signals p95 633 ms; probe 1613 ms at 17:52, after the close).

Root cause: after the time exit, a signal whose final outcome could not be walked (Kite 1m history down or not logged
in, or bars not complete yet) made EVERY build - each read past the kept window and each sample pass - ask Kite again
for every such underlying, queued on the shared history limiter while holding the build lock reads wait on; and every
build decoded the payload of every observed signal of every session for the family map. Now a read asks again only
after BARS_RETRY_SECONDS (the worker pass always asks) and the family map is decoded again only when the observed set
changes. Fails on the old code: the bar-fetch and payload-decode counts grow with every read. SIMULATED bars, a pinned
monotonic clock, no network."""
from __future__ import annotations

import asyncio
import json

import pytest

from ideas import observed_signals as ob
from ideas.tests.test_t333_observed_signals import add
from ideas.tests.test_t560_observed_outcomes import AFTER, Bars, flat, live, one, svc  # noqa: F401


@pytest.fixture(autouse=True)
def every_read_builds(monkeypatch):
    monkeypatch.setattr(ob, "MEMO_SECONDS", 0)
    monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 0)


def test_reads_do_not_ask_kite_again_for_missing_bars_inside_the_retry_window(live):
    add(live, "bo000001")
    ob.initialize(live)
    bars = Bars(error=RuntimeError("kite down"))
    service, _ = svc(live, AFTER, bars)
    mono = [5000.0]
    service.monotonic = lambda: mono[0]
    for _ in range(10):   # ten Desk polls after the close
        s = one(asyncio.run(service.view()), "bo000001")
        assert s["outcome"] is None and s["outcome_reason"] == "BARS_UNAVAILABLE"
        mono[0] += 5
    assert len(bars.calls) == 1                       # old code: 10 Kite history reads
    assert asyncio.run(service.record_outcomes()) == 0 and len(bars.calls) == 2   # the worker always asks
    bars.error, bars.series = None, {256265: flat()}
    mono[0] += ob.BARS_RETRY_SECONDS
    s = one(asyncio.run(service.view()), "bo000001")
    assert s["outcome"]["first_event"] == "TIME" and len(bars.calls) == 3
    asyncio.run(service.view())
    assert len(bars.calls) == 3                       # a final outcome is kept: never asked again


def test_incomplete_bars_are_retried_after_the_window_only(live):
    add(live, "bo000002")
    ob.initialize(live)
    bars = Bars({256265: flat(30)})                   # bars end long before the time exit
    service, _ = svc(live, AFTER, bars)
    mono = [0.0]
    service.monotonic = lambda: mono[0]
    assert one(asyncio.run(service.view()), "bo000002")["outcome_reason"] == "BARS_OPEN"
    assert one(asyncio.run(service.view()), "bo000002")["outcome_reason"] == "BARS_OPEN" and len(bars.calls) == 1
    mono[0] += ob.BARS_RETRY_SECONDS
    asyncio.run(service.view())
    assert len(bars.calls) == 2


def test_the_family_map_is_decoded_again_only_when_the_observed_set_changes(live, monkeypatch):
    add(live, "fm000001")
    service, _ = svc(live, AFTER, Bars({256265: flat()}))
    decoded = []
    real = json.loads

    def counting(text, *a, **k):
        decoded.append(text)
        return real(text, *a, **k)
    monkeypatch.setattr(ob.json, "loads", counting)
    first = service._families()
    n = len(decoded)
    assert first == service._families() and len(decoded) == n      # old code: decoded every signal again
    add(live, "fm000002")
    assert set(service._families()) == {"fm000001", "fm000002"} and len(decoded) > n
