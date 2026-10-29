"""Engineering review 23 Oct 2026 P4: health shows a failing ideas pass.

Live 23 Oct 13:27-14:06 IST the ideas worker kept beating while every fast pass failed, so /health/ready, the System
status and the watchdog all said healthy. Now the worker is DEGRADED after ``degraded_after`` failed passes in a row
(IDEAS_FAST_PASS_DEGRADED_AFTER, default 3) or when no pass completed for ``stall_s`` in session; readiness (liveness)
is unchanged and ``degraded`` names ``ideas_fast_pass``. Fixed clock throughout.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import system_status
from orchestrator.ideas.pacing import PassTuning
from market_observability.supervisor import Supervisor, SupervisorConfig
from orchestrator import clock as clk
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc
T0 = at_ist(SESSION, "13:27").astimezone(UTC)


def _wired(tmp_path, monkeypatch):
    service, _, _ = build_service(tmp_path, symbols=2, watch=1, scale=100.0, monkeypatch=monkeypatch)
    clock = {"now": T0}
    service.clock = lambda: clock["now"]
    service.tuning = PassTuning()                     # documented defaults: 3 passes, 180 s
    outcome = {"error": ValueError("inbox event INDEX_PLAN:NIFTY already exists with different content")}

    async def fast_pass(now=None):
        if outcome["error"]:
            raise outcome["error"]
        return 0
    monkeypatch.setattr(service, "fast_pass", fast_pass)
    sv = Supervisor(config=SupervisorConfig(), clock=clk)
    sv.add_degraded_check("ideas_fast_pass", service.fast_pass_degraded)
    return service, sv, clock, outcome


def _pass(service, clock) -> None:
    clock["now"] += timedelta(minutes=1)
    try:
        asyncio.run(service._run_fast())
    except ValueError:
        pass


def test_three_failing_passes_are_degraded_and_one_good_pass_clears_it(tmp_path, monkeypatch):
    service, sv, clock, outcome = _wired(tmp_path, monkeypatch)
    for _ in range(2):
        _pass(service, clock)
    assert sv.readiness()["degraded"] == []                            # two failures: not yet
    _pass(service, clock)
    ready = sv.readiness()
    assert ready["degraded"] == ["ideas_fast_pass"] and ready["ready"] is True   # alive, but not doing its work
    assert "3 fast passes in a row failed" in ready["degraded_detail"][0]["reason"]
    assert service.state["fast_pass_failures"] == 3
    outcome["error"] = None
    _pass(service, clock)
    assert sv.readiness()["degraded"] == [] and service.state["fast_pass_failures"] == 0


def test_no_completed_pass_for_three_minutes_in_session_is_degraded_only_in_session(tmp_path, monkeypatch):
    service, sv, clock, outcome = _wired(tmp_path, monkeypatch)
    outcome["error"] = None
    _pass(service, clock)                                              # one completed pass at 13:28
    clock["now"] += timedelta(seconds=180)
    assert sv.degraded() == []                                         # exactly the limit: fine
    clock["now"] += timedelta(seconds=1)
    assert [d["name"] for d in sv.degraded()] == ["ideas_fast_pass"]
    assert "no fast pass completed for 181 s" in sv.degraded()[0]["reason"]
    service.sessions.session = "CLOSED"                                # off session nothing is due
    assert sv.degraded() == []


def test_a_broken_check_counts_as_degraded():
    sv = Supervisor(config=SupervisorConfig(), clock=clk)

    def broken():
        raise RuntimeError("boom")
    sv.add_degraded_check("ideas_fast_pass", broken)
    assert sv.readiness()["degraded"] == ["ideas_fast_pass"]


def test_the_system_status_workers_source_warns_on_a_degraded_loop(tmp_path, monkeypatch):
    service, sv, clock, _ = _wired(tmp_path, monkeypatch)
    monkeypatch.setattr(sv, "states", lambda: {"ideas_worker": {
        "state": "running", "required": True, "restarts": 0, "seconds_since_heartbeat": 1.0, "max_silence": 900,
        "last_error": None, "last_error_at": None}})
    read = system_status.workers_source(sv, lambda: datetime(2026, 10, 6, 8, 0, tzinfo=UTC))
    assert asyncio.run(read())["status"] == system_status.OK
    for _ in range(3):
        _pass(service, clock)
    out = asyncio.run(read())
    assert out["status"] == system_status.WARN and out["degraded"][0]["name"] == "ideas_fast_pass"
    assert out["alarms"] == [{"code": "WORKER_DEGRADED", "message": out["reason"]}]


@pytest.mark.parametrize("raw,expected", [(None, 3), ("5", 5), ("0", 1), ("x", 3)])
def test_the_failure_count_comes_from_the_environment(raw, expected):
    env = {} if raw is None else {"IDEAS_FAST_PASS_DEGRADED_AFTER": raw}
    tuning = PassTuning.from_env(env)
    assert tuning.degraded_after == expected and tuning.stall_s == 180.0
