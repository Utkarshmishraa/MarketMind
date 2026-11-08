"""T-252 / WS-C timeliness: the live idea passes on a fake Kite (ideas/tests/fake_kite.py).

Baseline measured with this harness on the pre-change code (235 symbols, 40 watchlist, 0.7 s Kite round trip, 2/s
limiter): ONE pass = 511 sequential history requests (15m 40, 5m 235, 1m 236), about 568 s of Kite time, then a 300 s
sleep (production adds the option series, so ~14 minutes). These tests pin the new behaviour.
"""
from __future__ import annotations

import asyncio
from datetime import timezone


from ideas import clock as clk
from ideas.ideas.pacing import PassTuning
from ideas.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


def tuned(service, **overrides):
    values = dict(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    values.update(overrides)
    service.tuning = PassTuning(**values)


class SteppingClock(clk.ManualClock):
    """T-1541: a fixed clock that moves only by the waits the code under test asks for (a limiter sleep advances it by
    exactly that much), so grant spacing is decided by the limiter alone and never by gate load."""

    async def sleep(self, seconds: float) -> None:
        self.advance(max(0.0, seconds))
        await asyncio.sleep(0)


def record_grants(limiter):
    """The grant time the limiter itself decided for each request (its ``now`` at the grant = next_at - interval).
    T-994 RECURRING (18 Oct, 0.307 s seen): reading the clock again after the grant, even in the same task step, lets
    the operating system pause the process between the limiter's decision and the read (a few ms under gate load,
    which this 100x-scaled test turns into tenths of a second); the decision itself is what Kite sees."""
    grants, original = [], limiter.wait

    async def wait(*args, **kwargs):
        await original(*args, **kwargs)
        grants.append(limiter.next_at - limiter.interval)
    limiter.wait = wait
    return grants


def test_grant_spacing_holds_even_when_a_granted_request_resumes_late():
    # the old measure (stamp gaps at Kite) failed this although the limiter was right
    from ideas.ideas.pacing import RateLimiter
    limiter = RateLimiter(200.0)                                 # 5 ms interval
    grants = record_grants(limiter)
    kite_stamps = []
    clock = SteppingClock(at_ist(SESSION, "11:00"))

    async def run():
        second_sent = asyncio.Event()

        async def request(i):
            await limiter.wait()
            if i == 0:
                await second_sent.wait()                         # the first granted task resumes late: after the next
            kite_stamps.append(clock.monotonic())
            if i == 1:
                second_sent.set()
        await asyncio.gather(*(request(i) for i in range(4)))
    with clk.use(clock):
        asyncio.run(run())
    stamps = sorted(kite_stamps)
    assert min(b - a for a, b in zip(stamps, stamps[1:])) < 0.005 / 2   # a stamp gap shrinks...
    assert min(b - a for a, b in zip(grants, grants[1:])) >= 0.005 - 1e-6   # ...the grants never do


def test_the_slow_families_run_in_their_own_pass_and_share_the_limiter(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=30, watch=10, scale=100.0, monkeypatch=monkeypatch)
    tuned(service)
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert {r[1] for r in kite.requests} <= {"15m", "5m"}        # no 1-minute staged series in the slow pass
    assert service.limiter.granted == kite.count


