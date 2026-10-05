"""T-250 WS-A / ADR-1: the decision cycle runs from the server, single-flight, market-hours aware."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator.decision_scheduler import CycleRunner, DecisionScheduler
from orchestrator.session import MarketSessionEngine

IST = timezone(timedelta(hours=5, minutes=30))
MONDAY_ACTIVE = datetime(2026, 10, 5, 10, 30, tzinfo=IST)      # a verified trading day, ACTIVE session
MONDAY_EVENING = datetime(2026, 10, 5, 19, 0, tzinfo=IST)
SATURDAY = datetime(2026, 10, 3, 11, 0, tzinfo=IST)


def test_overlapping_callers_share_one_cycle():
    async def run():
        calls = []

        async def cycle(trigger):
            calls.append(trigger)
            await asyncio.sleep(0.05)
            return {"decision": {"id": len(calls)}}

        runner = CycleRunner(cycle, min_manual_interval=0)
        results = await asyncio.gather(runner.run("scheduler"), runner.run("manual"), runner.run("manual"))
        assert calls == ["scheduler"]
        assert [r["decision"]["id"] for r in results] == [1, 1, 1]
        assert sum(1 for r in results if r.get("joined_running_cycle")) == 2
        await runner.run("manual")
        assert len(calls) == 2
    asyncio.run(run())


def test_manual_refresh_is_rate_limited_but_the_scheduler_is_not():
    async def run():
        calls = []

        async def cycle(trigger):
            calls.append(trigger)
            return {"decision": {"id": len(calls)}}

        runner = CycleRunner(cycle, min_manual_interval=60)
        await runner.run("scheduler")
        again = await runner.run("manual")
        assert again["rate_limited"] is True and again["retry_after_seconds"] > 0 and calls == ["scheduler"]
        await runner.run("scheduler")
        assert calls == ["scheduler", "scheduler"]
    asyncio.run(run())


def test_a_failed_cycle_is_recorded_and_the_next_one_can_run():
    async def run():
        outcomes = iter([RuntimeError("provider down"), {"decision": {}}])

        async def cycle(trigger):
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        runner = CycleRunner(cycle, min_manual_interval=0)
        with pytest.raises(RuntimeError):
            await runner.run("scheduler")
        assert "provider down" in runner.state["last_error"] and runner.state["consecutive_errors"] == 1
        await runner.run("scheduler")
        assert runner.state["last_error"] is None and runner.state["runs"] == 1
    asyncio.run(run())


def _scheduler(clock_value, cycles, sleeps, *, enabled=True):
    async def cycle(trigger):
        cycles.append(trigger)
        return {"decision": {}}

    runner = CycleRunner(cycle, min_manual_interval=0)

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 3:
            raise asyncio.CancelledError
        await asyncio.sleep(0)

    scheduler = DecisionScheduler(runner, sessions=MarketSessionEngine(), clock=lambda: clock_value, sleep=fake_sleep)
    scheduler.enabled = enabled
    return scheduler


def test_scheduler_runs_every_interval_in_session_with_no_browser_and_exposes_next_run():
    async def run():
        cycles, sleeps = [], []
        scheduler = _scheduler(MONDAY_ACTIVE, cycles, sleeps)
        scheduler.interval = 30
        with pytest.raises(asyncio.CancelledError):
            await scheduler.loop()
        assert cycles == ["scheduler"] * 3 or len(cycles) >= 2
        assert all(0 < s <= 30 for s in sleeps)
        status = scheduler.status()
        assert status["session"] == "ACTIVE" and status["next_run_at"] and status["last_run_at"]
        assert status["last_error"] is None and status["runs"] >= 2
    asyncio.run(run())


@pytest.mark.parametrize("moment", [MONDAY_EVENING, SATURDAY])
def test_scheduler_does_nothing_outside_market_hours_and_says_why(moment):
    async def run():
        cycles, sleeps = [], []
        scheduler = _scheduler(moment, cycles, sleeps)
        with pytest.raises(asyncio.CancelledError):
            await scheduler.loop()
        assert cycles == []
        assert "no cycles outside market hours" in scheduler.status()["idle_reason"]
        assert scheduler.status()["next_run_at"] is None
    asyncio.run(run())


def test_preopen_uses_its_own_slower_interval():
    scheduler = DecisionScheduler(CycleRunner(lambda t: None))
    from orchestrator.session import MarketSession
    assert scheduler.interval_for(MarketSession.PRE_MARKET) == scheduler.preopen_interval == 60
    assert scheduler.interval_for(MarketSession.ACTIVE) == scheduler.interval == 30
    assert scheduler.interval_for(MarketSession.CLOSED) is None


def test_scheduler_survives_a_cycle_exception():
    async def run():
        count = []

        async def cycle(trigger):
            count.append(1)
            raise RuntimeError("analysis failed")

        sleeps = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) >= 3:
                raise asyncio.CancelledError
            await asyncio.sleep(0)

        scheduler = DecisionScheduler(CycleRunner(cycle, min_manual_interval=0), clock=lambda: MONDAY_ACTIVE,
                                      sleep=fake_sleep)
        scheduler.enabled = True
        with pytest.raises(asyncio.CancelledError):
            await scheduler.loop()
        assert len(count) == 3 and scheduler.status()["consecutive_errors"] == 3
    asyncio.run(run())


def test_status_and_health_expose_the_scheduler_in_the_real_app(tmp_path, monkeypatch):
    """With the scheduler enabled and a replayed in-session clock the app records decisions with no client calls."""
    import httpx
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.providers import ProviderManager
    from orchestrator.storage import Repository
    from orchestrator.tests.test_runtime import make_settings
    import time

    monkeypatch.setenv("DECISION_SCHEDULER_ENABLED", "true")
    monkeypatch.setenv("DECISION_SCHEDULER_INTERVAL_SECONDS", "1")
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_base_url=None, insight_option_base_url=None)
    repo = Repository(settings.database_path)
    manager = ProviderManager(settings, repo, httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(503, json={"detail": "simulated"}))))
    # Pretend it is 10:30 IST on a trading day so the calendar allows cycles.
    import orchestrator.decision_scheduler as ds
    real = ds.DecisionScheduler.__init__

    def patched(self, *a, **k):
        real(self, *a, clock=lambda: MONDAY_ACTIVE, **k)
    monkeypatch.setattr(ds.DecisionScheduler, "__init__", patched)
    app = create_app(settings, repo, manager)
    with TestClient(app) as client:                      # no browser, no POST /refresh
        deadline = time.time() + 8
        status = {}
        while time.time() < deadline:
            status = client.get("/api/orchestrator/status").json()["scheduler"]
            if status["runs"] + status["consecutive_errors"] >= 1:
                break
            time.sleep(0.1)
        health = client.get("/health").json()
    assert status["enabled"] is True and status["last_trigger"] == "scheduler"
    assert health["workers"]["decision_scheduler"]["state"] == "running"
