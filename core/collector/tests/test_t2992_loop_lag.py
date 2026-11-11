"""T-2992 (6 Nov service audit F16): collector /health shows the event loop's lag (p95 over 5 min) and writes one event
per window when it is over the UNCALIBRATED limit. Fixed clock; no Kite."""
import asyncio

from collector import service
from collector.loop_lag import LIMIT_MS, LoopLag, p95
from collector.tests.fake_ticker import FakeTicker
from collector.tests.test_service import CAL, FakeGateway, at, make_cfg


def test_p95_is_nearest_rank_and_none_without_samples():
    assert p95([]) is None
    assert p95([float(i) for i in range(1, 101)]) == 95.0
    assert p95([3.0]) == 3.0


def test_window_drops_old_samples_and_alerts_once_per_window():
    alerts = []
    gauge = LoopLag(on_high=alerts.append, clock=lambda: 0.0, window_s=300.0, limit_ms=100.0)
    for t in range(0, 20):
        gauge.record(float(t), 5.0)
    assert gauge.summary(19.0)["p95_ms"] == 5.0 and not gauge.summary(19.0)["over_limit"] and alerts == []
    for t in range(20, 60):
        gauge.record(float(t), 400.0)              # the loop is blocked: p95 crosses the limit
    assert gauge.summary(59.0)["over_limit"] and gauge.summary(59.0)["max_ms"] == 400.0
    assert len(alerts) == 1 and alerts[0]["limit_status"] == "UNCALIBRATED"
    gauge.record(400.0, 400.0)                     # a window later, still high: one more event
    assert len(alerts) == 2
    assert gauge.summary(400.0)["samples"] == 1    # the samples before 100.0 left the window
    assert gauge.summary(1000.0) == {**gauge.summary(1000.0), "p95_ms": None, "samples": 0, "over_limit": False}


def test_run_samples_only_while_active():
    active = [False]
    gauge = LoopLag(active=lambda: active[0], sample_s=0.001)

    async def go():
        task = asyncio.create_task(gauge.run())
        await asyncio.sleep(0.02)
        idle = len(gauge.samples)
        active[0] = True
        await asyncio.sleep(0.05)
        task.cancel()
        return idle, len(gauge.samples)
    idle, busy = asyncio.run(go())
    assert idle == 0 and busy > 0
    assert all(lag >= 0 for _, lag in gauge.samples)


def test_engine_health_carries_the_loop_lag_block(tmp_path):
    async def go():
        eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, port=FakeTicker(), credentials=lambda: ("k", "t"),
                             now=lambda: at(10, 0), gateway=FakeGateway(), calendar=CAL, auto_backfill=False)
        eng.loop_lag.record(eng.loop_lag.clock(), LIMIT_MS + 50)
        return eng.health()
    health = asyncio.run(go())
    block = health["loop_lag"]
    assert block["samples"] == 1 and block["over_limit"] is True and block["limit_ms"] == LIMIT_MS
    assert health["status"] != "DISABLED" or "loop" not in health["reason"].lower()   # observe-only: never a reason
