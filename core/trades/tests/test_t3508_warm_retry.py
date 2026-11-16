"""T-3508 follow-up (coordinator 13 Nov 2026): a REQUIRED start-up warm read that failed was never asked again, so
readiness stayed 503 until the process restarted. Now the shared runner (shared/startup_warm.py) retries it with
back-off + jitter up to a configured limit (RetryPolicy, settings registry ops.startup_warm_retry_*, OWNER_CHOICE);
readiness stays honestly 503 'failed' until a retry succeeds, then recovers on its own; each read's status shows its
attempts and last error. Optional reads are not retried. No real waits: the retry wait is a fake that records the
seconds and holds until the test lets it go; the jitter is a seeded Random. No network, no Kite."""
from __future__ import annotations

import asyncio
import random
from pathlib import Path

import yaml

from shared.startup_warm import RetryPolicy, StartupWarm

REGISTRY = Path(__file__).resolve().parents[2] / "config" / "settings_registry.yaml"
POLICY = RetryPolicy(first_s=15.0, max_s=120.0, jitter=0.5, limit=20)


class Gate:
    """The retry wait: records the seconds asked and holds until ``let(n)``."""

    def __init__(self) -> None:
        self.waits: list[float] = []
        self.permits = asyncio.Queue()

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        await self.permits.get()

    def let(self) -> None:
        self.permits.put_nowait(True)


async def _settle(times: int = 20) -> None:
    for _ in range(times):
        await asyncio.sleep(0)                 # scheduling only


def test_a_failed_required_read_is_retried_and_readiness_recovers_without_a_restart():
    async def main():
        gate, answers = Gate(), [503, "boom", 200]

        async def get(name, path):
            if name == "desk":
                answer = answers.pop(0)
                if answer == "boom":
                    raise ConnectionError("SIMULATED market-data restarting")
                return answer
            return 200
        warm = StartupWarm(20.0, (("desk", "/a"), ("plan", "/b")), retry=POLICY, sleep=gate.sleep,
                           rng=random.Random(3))
        await warm.start(get)
        await _settle()
        snap = warm.snapshot()
        assert warm.ready() is False and snap["state"] == "failed"          # honest 503 while it retries
        assert snap["reads"]["desk"] | {"seconds": None} == {
            "status": 503, "seconds": None, "required": True, "outcome": "failed", "attempts": 1,
            "last_error": "HTTP 503", "gave_up": False, "retrying": True, "retry_mode": "backoff"}
        gate.let()
        await _settle()
        desk = warm.snapshot()["reads"]["desk"]
        assert warm.ready() is False and desk["attempts"] == 2 and desk["last_error"] == "ConnectionError"
        gate.let()
        await _settle()
        desk = warm.snapshot()["reads"]["desk"]
        # old code: never asked again, ready only after a restart
        assert warm.ready() is True and warm.snapshot()["state"] == "warm"
        assert desk["outcome"] == "ok" and desk["attempts"] == 3 and desk["last_error"] == "ConnectionError"
        assert len(gate.waits) == 2
        assert 15.0 <= gate.waits[0] <= 22.5 and 30.0 <= gate.waits[1] <= 45.0   # back-off + bounded jitter
        warm.stop()
    asyncio.run(main())


def test_past_its_limit_a_read_is_retried_slowly_and_readiness_returns_without_a_restart():
    """T-3534 (review 14 Nov 2026): a read past the retry limit was never asked again (readiness 503 until a restart).
    Now it shows gave_up (fast retries spent) and keeps retrying every slow_s; a later success makes the service ready."""
    async def main():
        gate, answers = Gate(), [503, 503, 503, 503, 200]

        async def get(name, path):
            return answers.pop(0)
        warm = StartupWarm(20.0, (("desk", "/a"),), retry=RetryPolicy(15.0, 120.0, 0.5, 2, slow_s=600.0),
                           sleep=gate.sleep, rng=random.Random(1))
        await warm.start(get)
        for _ in range(2):
            await _settle()
            gate.let()
        await _settle()
        desk = warm.snapshot()["reads"]["desk"]
        assert desk["attempts"] == 3 and desk["gave_up"] is True
        assert desk["retrying"] is True and desk["retry_mode"] == "slow"           # old code: retrying False, for good
        assert warm.ready() is False and warm.snapshot()["state"] == "failed" and len(gate.waits) == 3
        assert 600.0 <= gate.waits[2] <= 900.0                                      # the slow wait, with its jitter
        gate.let()
        await _settle()
        assert warm.snapshot()["reads"]["desk"]["attempts"] == 4 and warm.ready() is False
        gate.let()
        await _settle()
        desk = warm.snapshot()["reads"]["desk"]
        assert warm.ready() is True and desk["outcome"] == "ok" and desk["attempts"] == 5
        assert warm.snapshot()["state"] == "warm" and len(gate.waits) == 4
        warm.stop()
    asyncio.run(main())


def test_a_hung_read_times_out_and_is_retried_instead_of_pending_forever():
    """T-3534: the in-process GET had no timeout, so a read that never answered stayed pending (readiness 'incomplete')
    forever. Each attempt is now bounded by read_timeout_s: it fails as Timeout and is retried like any failure."""
    async def main():
        gate, hung = Gate(), asyncio.Event()
        calls = []

        async def get(name, path):
            calls.append(name)
            if len(calls) == 1:
                await hung.wait()                    # never set: the hung source
            return 200
        warm = StartupWarm(0.0, (("desk", "/a"),), retry=RetryPolicy(15.0, 120.0, 0.0, 3, read_timeout_s=0.01),
                           sleep=gate.sleep)
        await warm.start(get)
        for _ in range(400):                         # the 10 ms attempt bound is the only real wait
            if gate.waits:
                break
            await asyncio.sleep(0.005)
        desk = warm.snapshot()["reads"]["desk"]
        assert desk["outcome"] == "failed" and desk["last_error"] == "Timeout" and desk["timed_out"] is True
        assert desk["retrying"] is True and warm.ready() is False                    # old code: pending, never retried
        gate.let()
        await _settle()
        assert warm.ready() is True and warm.snapshot()["reads"]["desk"]["attempts"] == 2
        warm.stop()
    asyncio.run(main())


def test_an_optional_read_is_not_retried():
    async def main():
        gate = Gate()

        async def get(name, path):
            return 500 if name == "review" else 200
        warm = StartupWarm(20.0, (("desk", "/a"), ("review", "/b")), optional={"review"}, retry=POLICY,
                           sleep=gate.sleep)
        await warm.start(get)
        await _settle()
        assert gate.waits == [] and warm.ready() is True and warm.snapshot()["state"] == "degraded"
        assert "retrying" not in warm.snapshot()["reads"]["review"]
    asyncio.run(main())


def test_the_wait_doubles_to_its_cap_with_bounded_jitter():
    rng = random.Random(0)
    for n, base in ((1, 15.0), (2, 30.0), (3, 60.0), (4, 120.0), (9, 120.0)):
        assert base <= POLICY.wait(n, rng) <= base * 1.5


def test_the_retry_values_come_from_the_environment_and_are_registered(monkeypatch):
    assert RetryPolicy.from_env() == RetryPolicy(15.0, 120.0, 0.5, 20, 90.0, 600.0)
    monkeypatch.setenv("STARTUP_WARM_RETRY_SECONDS", "20")
    monkeypatch.setenv("STARTUP_WARM_RETRY_MAX_SECONDS", "60")
    monkeypatch.setenv("STARTUP_WARM_RETRY_JITTER", "0.25")
    monkeypatch.setenv("STARTUP_WARM_RETRY_LIMIT", "5")
    monkeypatch.setenv("STARTUP_WARM_READ_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("STARTUP_WARM_SLOW_RETRY_SECONDS", "300")
    assert RetryPolicy.from_env() == RetryPolicy(20.0, 60.0, 0.25, 5, 45.0, 300.0)
    monkeypatch.setenv("STARTUP_WARM_RETRY_JITTER", "7")             # out of range: the default
    assert RetryPolicy.from_env().jitter == 0.5
    rows = {r["source"].get("name"): r for r in yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))["settings"]
            if r["source"].get("kind") == "env"}
    for name, default in (("STARTUP_WARM_RETRY_SECONDS", 15), ("STARTUP_WARM_RETRY_MAX_SECONDS", 120),
                          ("STARTUP_WARM_RETRY_JITTER", 0.5), ("STARTUP_WARM_RETRY_LIMIT", 20),
                          ("STARTUP_WARM_READ_TIMEOUT_SECONDS", 90), ("STARTUP_WARM_SLOW_RETRY_SECONDS", 600)):
        assert name in rows, name
        assert float(rows[name]["default"]) == default and rows[name]["status"] == "OWNER_CHOICE"   # T-1023: plumbing pace
