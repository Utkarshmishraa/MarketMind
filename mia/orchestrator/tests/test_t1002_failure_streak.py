"""T-1002 (b): a supervised loop that keeps failing raises ONE Operations incident, the first good pass clears it,
and a single failed pass raises nothing. T-1619: a ManualClock installed on orchestrator.clock; no real sleeps."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from orchestrator import batch_health
from orchestrator import clock as clk
from market_observability.supervisor import Supervisor, SupervisorConfig

T0 = datetime(2026, 10, 26, 4, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def clock():
    with clk.use(clk.ManualClock(T0)) as manual:
        yield manual


def _sv(**kw):
    events = []
    cfg = SupervisorConfig(backoff_initial=0.0, backoff_max=0.0, failed_after=3, healthy_after=60,
                           incident_after=kw.pop("incident_after", 10),
                           incident_after_seconds=kw.pop("incident_after_seconds", 300.0))
    return Supervisor(record=lambda e, d: events.append((e, d)), config=cfg, clock=clk), events


def _names(events):
    return [e for e, _ in events]


def test_ten_failures_in_a_row_raise_one_incident_and_recovery_clears_it():
    sv, events = _sv()
    for _ in range(25):
        sv.report("monitor_quotes.equity", ConnectionError("orchestrator unreachable"))
    failing = [d for e, d in events if e == "worker_failing"]
    assert len(failing) == 1                                   # one incident, not one per pass
    incident = failing[0]
    assert incident["worker"] == "monitor_quotes.equity" and incident["consecutive_failures"] == 10
    assert incident["error_class"] == "ConnectionError" and incident["severity"] == "INCIDENT"
    assert incident["level"] == "ERROR" and "orchestrator unreachable" in incident["error"]
    assert sv.failing()[0]["worker"] == "monitor_quotes.equity"
    sv.report("monitor_quotes.equity")                         # one good pass
    recovered = [d for e, d in events if e == "worker_recovered"]
    assert len(recovered) == 1 and recovered[0]["failures"] == 25 and recovered[0]["level"] == "INFO"
    assert sv.failing() == []
    sv.report("monitor_quotes.equity")                         # further good passes record nothing more
    assert _names(events).count("worker_recovered") == 1


def test_a_single_blip_or_a_short_run_of_failures_raises_nothing():
    sv, events = _sv()
    sv.report("deliver_events", RuntimeError("blip"))
    sv.report("deliver_events")
    for _ in range(9):
        sv.report("deliver_events", RuntimeError("x"))
    sv.report("deliver_events")
    assert events == []                                        # no incident, and no "recovered" for nothing


def test_five_minutes_of_failing_raise_the_incident_before_ten_passes(clock):
    sv, events = _sv()
    sv.report("order_history", TimeoutError("slow"))
    clock.advance(299)
    sv.report("order_history", TimeoutError("slow"))
    assert "worker_failing" not in _names(events)
    clock.advance(2)                                           # 301 s since the first failure, 3 failures
    sv.report("order_history", TimeoutError("slow"))
    failing = [d for e, d in events if e == "worker_failing"]
    assert len(failing) == 1 and failing[0]["consecutive_failures"] == 3
    assert failing[0]["failing_for_seconds"] == 301.0
    assert failing[0]["failing_since"] == T0.isoformat()            # stamped from the installed clock, not the wall


def test_one_failure_after_a_long_quiet_time_is_still_a_blip(clock):
    sv, events = _sv()
    clock.advance(10_000)
    sv.report("personal_sync", OSError("x"))
    assert events == []


def test_streaks_are_per_loop_and_a_new_streak_raises_a_new_incident():
    sv, events = _sv(incident_after=3)
    for _ in range(3):
        sv.report("a", ValueError("1"))
        sv.report("b", ValueError("2"))
    assert sorted(d["worker"] for e, d in events if e == "worker_failing") == ["a", "b"]
    sv.report("a")
    for _ in range(3):
        sv.report("a", ValueError("again"))
    assert _names(events).count("worker_failing") == 3
    assert [d["worker"] for e, d in events if e == "worker_recovered"] == ["a"]


def test_heartbeats_and_the_back_off_follow_the_installed_clock(clock):
    """T-1619: heartbeat age, staleness and the restart back-off read orchestrator.clock (old code: time.monotonic and
    asyncio.sleep, so a ManualClock moved nothing and the back-off waited for real)."""
    async def run():
        sv, events = _sv()
        sv.config = SupervisorConfig(backoff_initial=3600.0, backoff_max=3600.0, failed_after=5, healthy_after=60)
        crashes = []

        async def beating():
            await asyncio.sleep(30)

        async def crashing():
            crashes.append(1)
            if len(crashes) == 1:
                raise RuntimeError("x")
            await asyncio.sleep(30)

        sv.spawn("w", beating, max_silence=120)
        sv.spawn("c", crashing)
        for _ in range(50):
            await asyncio.sleep(0)
        assert len(crashes) == 2                     # an hour's back-off on the ManualClock only yields
        clock.advance(100)
        assert sv.states()["w"] == {**sv.states()["w"], "state": "running", "seconds_since_heartbeat": 100.0}
        clock.advance(21)
        assert sv.states()["w"]["state"] == "stale"
        sv.beat("w")
        assert sv.states()["w"]["state"] == "running"
        assert events[0] == ("supervisor_started", {"level": "INFO", "started_at": T0.isoformat()})
        await sv.stop()
    asyncio.run(run())


def test_report_never_raises_even_when_the_incident_sink_fails():
    def bad_sink(*_):
        raise OSError("sink down")
    sv = Supervisor(record=bad_sink, config=SupervisorConfig(incident_after=2), clock=clk)
    for _ in range(3):
        sv.report("w", RuntimeError("x"))
    sv.report("w")


def test_a_worker_that_crashes_again_and_again_raises_one_incident():
    async def run():
        sv, events = _sv(incident_after=3)
        sv.config = SupervisorConfig(backoff_initial=0.0, backoff_max=0.0, failed_after=2, healthy_after=60,
                                     incident_after=3)
        runs = []

        async def worker():
            runs.append(1)
            if len(runs) <= 6:
                raise RuntimeError("disk I/O error")
            await asyncio.sleep(30)

        sv.spawn("deliver_outbox", worker)
        for _ in range(200):
            await asyncio.sleep(0)
            if len(runs) > 6:
                break
        await sv.stop()
        assert _names(events)[0] == "supervisor_started"
        assert _names(events).count("worker_failed") == 6          # the per-crash record is unchanged
        failing = [d for e, d in events if e == "worker_failing"]
        assert len(failing) == 1 and failing[0]["source"] == "crash" and failing[0]["worker"] == "deliver_outbox"
    asyncio.run(run())


def test_the_reporter_hands_a_component_a_bound_report():
    sv, events = _sv(incident_after=2)
    report = sv.reporter("decision_scheduler")
    report(RuntimeError("cycle"))
    report(RuntimeError("cycle"))
    report(None)
    assert _names(events) == ["worker_failing", "worker_recovered"]
    assert all(d["worker"] == "decision_scheduler" for _, d in events)


def test_decision_scheduler_reports_each_cycle_outcome():
    from orchestrator.decision_scheduler import DecisionScheduler
    from orchestrator.session import MarketSession

    outcomes = []

    class Runner:
        calls = 0

        async def run(self, trigger):
            Runner.calls += 1
            if Runner.calls <= 2:
                raise RuntimeError("provider down")
            raise asyncio.CancelledError   # ends the loop after the third cycle

    class Sessions:
        def current_session(self, _now):
            return MarketSession.ACTIVE

    async def no_sleep(_):
        return None

    scheduler = DecisionScheduler(Runner(), sessions=Sessions(), sleep=no_sleep,
                                  report=lambda error=None: outcomes.append(type(error).__name__ if error else None))
    scheduler.enabled = True
    try:
        asyncio.run(scheduler.loop())
    except asyncio.CancelledError:
        pass
    assert outcomes == ["RuntimeError", "RuntimeError"]


# ---- the Batch / Operations page -------------------------------------------------------------------------------
def _event(name, service, at, **data):
    return {"event": name, "service": service, "timestamp": at, "data": data}


def test_batch_health_shows_an_open_incident_and_drops_it_on_recovery():
    failing = _event("worker_failing", "TRACKER", "2026-10-18T05:00:00+00:00", worker="monitor_quotes.equity",
                     consecutive_failures=10, failing_since="2026-10-18T04:59:40+00:00",
                     error_class="ConnectTimeout", error="ConnectTimeout: timed out")
    alerts = batch_health.worker_alerts([failing])
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["severity"] == "INCIDENT" and alert["kind"] == "WORKER_FAILING"
    assert alert["job"] == "tracker monitor_quotes.equity" and "ConnectTimeout" in alert["message"]
    recovered = _event("worker_recovered", "TRACKER", "2026-10-18T05:10:00+00:00", worker="monitor_quotes.equity")
    assert batch_health.worker_alerts([recovered, failing]) == []          # newest first
    restarted = _event("supervisor_started", "TRACKER", "2026-10-18T06:00:00+00:00")
    assert batch_health.worker_alerts([restarted, failing]) == []          # an earlier process's streak
    other = _event("supervisor_started", "ORCHESTRATOR", "2026-10-18T06:00:00+00:00")
    assert len(batch_health.worker_alerts([other, failing])) == 1          # another service restarting changes nothing


def test_build_snapshot_counts_the_worker_incident():
    settings = SimpleNamespace(jobs=[])
    failing = _event("worker_failing", "ORCHESTRATOR", "2026-10-18T05:00:00+00:00", worker="decision_scheduler",
                     consecutive_failures=10, error_class="RuntimeError")
    snap = batch_health.build_snapshot(settings=settings, state={}, events_config={}, source_status=[],
                                       ban_loaded=lambda d: True, is_trading_day=lambda d: False,
                                       today=date(2026, 10, 18), observed_at=datetime(2026, 10, 18, tzinfo=timezone.utc),
                                       worker_events=[failing])
    assert snap["incident_count"] == 1 and snap["alerts"][0]["kind"] == "WORKER_FAILING"


# ---- T-1002 live check (22 Oct): the liquidity quote batch reports to the supervisor -------------------------------
class _Answer:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class _Insight:
    """SIMULATED Insight option-quotes endpoint: 503 while ``down`` (Kite logged out), else a 200 with no quotes."""
    down = True

    def __init__(self, _timeout=None):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def get(self, url):
        if _Insight.down:
            return _Answer(503, {"detail": "Kite session expired"})
        return _Answer(200, {"quotes": {}, "invalid": [], "pending": []})


def test_a_failing_liquidity_quote_loop_raises_one_incident_shown_on_system(monkeypatch):
    from market_observability import supervisor as supervision
    from orchestrator.ideas import liquidity
    monkeypatch.setenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")
    liquidity.reset_quote_state()
    sv, events = _sv()
    sv.install()
    try:
        _Insight.down = True
        for _ in range(32):                                    # the 22 Oct morning: 32 failed batches in a row
            assert asyncio.run(liquidity._load_batch(["X26OCT100CE"], _Insight)) == {}
        failing = [d for e, d in events if e == "worker_failing"]
        assert len(failing) == 1 and failing[0]["worker"] == liquidity.QUOTE_LOOP
        assert failing[0]["error_class"] == "QuoteBatchFailed" and "HTTP 503" in failing[0]["error"]
        assert failing[0]["consecutive_failures"] == 10
        shown = _event("worker_failing", "ORCHESTRATOR", "2026-10-22T00:50:00+00:00", **failing[0])
        alerts = batch_health.worker_alerts([shown])
        assert len(alerts) == 1 and alerts[0]["severity"] == "INCIDENT" and liquidity.QUOTE_LOOP in alerts[0]["job"]
        _Insight.down = False
        asyncio.run(liquidity._load_batch(["X26OCT100CE"], _Insight))
        assert _names(events).count("worker_recovered") == 1 and sv.failing() == []
    finally:
        asyncio.run(sv.stop())
        liquidity.reset_quote_state()
    assert supervision._PROCESS is None                        # stop() hands the process report back (no-op)
    supervision.report_process(liquidity.QUOTE_LOOP, RuntimeError("x"))   # no supervisor running: nothing, no raise


def test_a_refused_liquidity_batch_counts_with_its_own_error_class(monkeypatch):
    from orchestrator.ideas import liquidity
    monkeypatch.setenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")

    class Refused(_Insight):
        async def get(self, url):
            raise ConnectionRefusedError("SIMULATED: Insight down")
    liquidity.reset_quote_state()
    sv, events = _sv(incident_after=3)
    sv.install()
    try:
        for _ in range(3):
            asyncio.run(liquidity._load_batch(["X26OCT100CE"], Refused))
        failing = [d for e, d in events if e == "worker_failing"]
        assert len(failing) == 1 and failing[0]["error_class"] == "ConnectionRefusedError"
    finally:
        asyncio.run(sv.stop())
        liquidity.reset_quote_state()
