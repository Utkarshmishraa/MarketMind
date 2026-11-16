"""T-2165: the worker supervisor is shared plumbing. It reads only the clock its caller passes (decisions passes the
engine clock seam so a sandbox keeps simulated time; trades passes the one real clock, shared.session.SYSTEM_CLOCK),
has no default clock, and no trades module imports decisions (orchestrator) code any more. Fixed clock; no real
sleeps."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared.observability import supervisor as supervision
from shared.observability.supervisor import STALE, Supervisor, SupervisorConfig, stop_tasks
from shared.session import SYSTEM_CLOCK

T0 = datetime(2026, 10, 29, 4, 0, tzinfo=timezone.utc)
CORE = Path(supervision.__file__).resolve().parents[2]


class FakeClock:
    def __init__(self) -> None:
        self.at, self.mono, self.slept = T0, 0.0, []

    def now(self) -> datetime:
        return self.at

    def monotonic(self) -> float:
        return self.mono

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        await asyncio.sleep(0)

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)
        self.mono += seconds


def test_a_supervisor_needs_its_callers_clock():
    with pytest.raises(TypeError):
        Supervisor(config=SupervisorConfig())


def test_stamps_heartbeats_and_back_off_follow_the_passed_clock():
    clock, events = FakeClock(), []
    sv = Supervisor(record=lambda e, d: events.append((e, d)), clock=clock,
                    config=SupervisorConfig(backoff_initial=5.0, backoff_max=5.0, incident_after=2))
    sv.report("loop", RuntimeError("x"))
    clock.advance(30)
    sv.report("loop", RuntimeError("y"))
    failing = [d for e, d in events if e == "worker_failing"]
    assert failing and failing[0]["failing_since"] == T0.isoformat() and failing[0]["failing_for_seconds"] == 30.0

    async def run():
        started = asyncio.Event()

        async def worker():
            started.set()
            await asyncio.Event().wait()

        sv.spawn("w", worker, max_silence=10)
        await started.wait()
        clock.advance(11)                               # only the passed clock moved: the worker is stale by it
        state = sv.states()["w"]["state"]
        await sv.stop(timeout=1.0)
        return state

    assert asyncio.run(run()) == STALE
    started = [d for e, d in events if e == "supervisor_started"]
    assert started and started[0]["started_at"] == (T0 + timedelta(seconds=30)).isoformat()


def test_the_crash_back_off_waits_on_the_passed_clock():
    clock = FakeClock()
    sv = Supervisor(clock=clock, config=SupervisorConfig(backoff_initial=5.0, backoff_max=5.0, backoff_jitter=0.0))

    async def run():
        async def crash():
            raise RuntimeError("boom")

        sv.spawn("w", crash)
        for _ in range(20):
            await asyncio.sleep(0)
            if clock.slept:
                break
        await sv.stop(timeout=1.0)

    asyncio.run(run())
    assert clock.slept and clock.slept[0] == 5.0


def test_system_clock_is_aware_utc_and_stop_tasks_is_bounded():
    assert SYSTEM_CLOCK.now().tzinfo is not None and SYSTEM_CLOCK.now().utcoffset() == timedelta(0)

    async def run():
        task = asyncio.get_running_loop().create_task(asyncio.Event().wait())
        await asyncio.sleep(0)
        return await stop_tasks([task], timeout=1.0), task

    pending, task = asyncio.run(run())
    assert pending == set() and task.cancelled()


def test_trades_imports_no_decisions_code_and_the_old_module_is_gone():
    offenders = [str(p.relative_to(CORE)) for p in (CORE / "trades").rglob("*.py")
                 if "tests" not in p.parts
                 and re.search(r"^\s*(from|import)\s+ideas\b", p.read_text(encoding="utf-8"), re.M)]
    assert offenders == []
    assert not (CORE / "ideas" / "supervisor.py").exists()
    from ideas import shutdown
    assert not hasattr(shutdown, "stop_tasks")


def test_t3510_crash_back_off_waits_carry_a_bounded_seeded_jitter():
    """T-3510: old code waited exactly 1, 2, 4 ... s, so workers that failed together restarted in step. Each wait is
    now the back-off times a random factor in (1 - jitter, 1]: never longer than the back-off, and repeatable with a
    seeded Random."""
    import random

    def waits(seed):
        clock = FakeClock()
        sv = Supervisor(clock=clock, rng=random.Random(seed),
                        config=SupervisorConfig(backoff_initial=4.0, backoff_max=16.0, backoff_jitter=0.25,
                                                failed_after=99))

        async def run():
            async def crash():
                raise RuntimeError("boom")

            sv.spawn("w", crash)
            for _ in range(200):
                await asyncio.sleep(0)
                if len(clock.slept) >= 4:
                    break
            await sv.stop(timeout=1.0)
        asyncio.run(run())
        return clock.slept[:4]

    first = waits(7)
    assert len(first) == 4 and first == waits(7)                       # seedable: same seed, same waits
    for wait, backoff in zip(first, (4.0, 8.0, 16.0, 16.0)):
        assert 0.75 * backoff < wait <= backoff                         # bounded by the back-off and the jitter
    assert first != [4.0, 8.0, 16.0, 16.0]                              # old code: exact, in step
    assert SupervisorConfig().backoff_jitter == 0.2