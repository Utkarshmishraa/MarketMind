"""T-2029: intraday option exits / entries first in the slow pass (alert timeliness review 26 Oct 2026, cause C1).

Live 26 Oct: every 5-minute intraday option exit (T2, trailing stop, stop) was saved 84-150 s after its bar close.
Root cause (mia/orchestrator/ideas/service.py ``_slow_pass`` and ``staged_pass``): the slow pass started at the same
second as the fast pass; the fast pass's armed lane held the one history queue (``limiter.hold``, 28 s measured), the
slow pass then ran the urgent equity head, and only after it did the option lane, whose ACTIVE ideas each need a
history top-up of their contract's 5-minute premium bars before the exit can be seen, queue behind the equity sweep.

Fix: the open intraday option ideas (exits; stop-watch crossed first) and then the near-trigger entry candidates are
served at the START of the slow pass, before any equity symbol, inside ``RateLimiter.first``: every other caller, the
fast pass's hold included, yields to them for at most ``PassTuning.first_yield_s`` (bounded, so the staged fast lane
is never starved). Virtual clock (T-267 harness): Kite round trips and the limiter cost virtual seconds.
"""
from __future__ import annotations

import asyncio
from datetime import timezone

from orchestrator import clock as clk
from orchestrator.ideas import service as service_module
from orchestrator.ideas.pacing import PassTuning, RateLimiter
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service
from orchestrator.tests.test_ideas_latency_t267 import VirtualPasses
from orchestrator.tests.test_t1340_option_exit_stop_watch import _fake_options

UTC = timezone.utc
IDEA_ID = "t1340-maxhealth"   # the INTRADAY_BREAKOUT idea _fake_options opens on S000 and stops on the 11:00 bar


def test_t2029_open_intraday_option_exit_is_decided_in_the_first_chunk_while_the_fast_pass_holds(tmp_path,
                                                                                               monkeypatch):
    with VirtualPasses(monkeypatch) as virtual:
        service, kite, names = build_service(tmp_path, symbols=40, watch=40, scale=1.0, latency_s=0.3,
                                             monkeypatch=monkeypatch)
        service.tuning = PassTuning(slow_budget_s=150.0, fast_budget_s=75.0, cycle_sleep_s=1.0, quote_screen=False)
        service.ban_list = None
        monkeypatch.setattr(service_module, "simulate_options", _fake_options)
        kite.breakout = set(range(2, 32))                    # 30 staged underlyings armed: a long fast armed lane
        kite.prices = {names[t - 1]: 101.5 for t in kite.breakout}
        clock = {"now": at_ist(SESSION, "10:31").astimezone(UTC)}
        service.clock = lambda: clock["now"]
        virtual.run(service.slow_pass(clock["now"]))         # opens the intraday option idea (ACTIVE)
        assert service.store.idea(IDEA_ID)["status"] == "ACTIVE"
        clock["now"] = at_ist(SESSION, "11:00").astimezone(UTC)
        virtual.run(service.fast_pass(clock["now"]))         # arms the staged lane

        clock["now"] = at_ist(SESSION, "11:06").astimezone(UTC)   # 5 s-ish after the 11:05 close of the stop bar
        kite.requests.clear()
        saved_at: dict[str, float] = {}
        real_commit = service._commit

        async def commit(fresh_slow, fresh_staged, now, params, sectors, bars_for):
            created = await real_commit(fresh_slow, fresh_staged, now, params, sectors, bars_for)
            if any(i.idea_id == IDEA_ID for i in fresh_slow) and IDEA_ID not in saved_at:
                saved_at[IDEA_ID] = virtual.time()
                saved_at["equity_requests"] = sum(1 for r in kite.requests if r[1] == "15m")
                saved_at["fast_1m_requests"] = sum(1 for r in kite.requests if r[1] == "1m")
            return created
        monkeypatch.setattr(service, "_commit", commit)

        async def both():
            fast = asyncio.ensure_future(service.fast_pass(clock["now"]))   # the fast pass takes its hold first
            await asyncio.sleep(0)
            started = clk.monotonic()
            await service.slow_pass(clock["now"])
            fast_created = await fast
            return started, fast_created
        started, _ = virtual.run(both())

    record = service.store.idea(IDEA_ID)
    assert record["status"] == "CLOSED" and record["events"][-1]["type"] == "STOP_HIT"
    assert saved_at[IDEA_ID] - started < 10.0, saved_at     # old code: after the fast armed lane, ~60 requests later
    assert saved_at["equity_requests"] == 0                 # before any of the 40 equity symbols
    lane = service.state["timeliness"]["slow_option_lane"]
    assert lane["first"] >= 1 and lane["reached"] == lane["candidates"]
    # the fast pass still completed: every armed underlying checked, none skipped
    timeliness = service.state["timeliness"]
    assert timeliness["fast_armed"] >= 20                   # the fast pass held the queue for a long armed lane
    assert timeliness["fast_skipped"] == 0 and timeliness["fast_checked"] >= timeliness["fast_armed"]


def test_t2029_the_fast_lane_yields_to_the_first_lane_only_for_the_bound(monkeypatch):
    """A first() lane that keeps asking goes ahead of the fast pass's held, urgent requests only for ``max_yield_s``;
    after it the fast pass is served again (no starvation)."""
    async def main():
        limiter = RateLimiter(10.0)                           # one grant every 0.1 s
        fast_granted: list[float] = []
        first_granted: list[float] = []

        async def fast():
            with limiter.hold():
                for _ in range(5):
                    await limiter.wait(urgent=True)
                    fast_granted.append(clk.monotonic())

        async def first_lane():
            with limiter.first(1.0):
                for _ in range(30):                           # 3 s of requests, far past the 1 s bound
                    await limiter.wait(urgent=False, deadline=clk.monotonic() + 60)
                    first_granted.append(clk.monotonic())

        begin = clk.monotonic()
        lane = asyncio.ensure_future(first_lane())
        await asyncio.sleep(0)
        await asyncio.gather(lane, fast())
        return begin, fast_granted, first_granted

    with VirtualPasses(monkeypatch) as virtual:
        begin, fast_granted, first_granted = virtual.run(main())
    assert len(first_granted) == 30 and len(fast_granted) == 5
    assert min(fast_granted) - begin >= 1.0 - 1e-6           # yielded while the first lane was due ...
    assert max(fast_granted) - begin < 2.5                   # ... but not for its whole 3 s (bounded)
    assert sum(1 for t in first_granted if t - begin < 1.0) >= 9   # the first lane had the queue for the bound


def test_t2029_first_yield_is_tunable_and_never_negative():
    assert PassTuning().first_yield_s == 20.0
    assert PassTuning.from_env({"IDEAS_OPTION_FIRST_YIELD_SECONDS": "8"}).first_yield_s == 8.0
    assert PassTuning.from_env({"IDEAS_OPTION_FIRST_YIELD_SECONDS": "-3"}).first_yield_s == 0.0
