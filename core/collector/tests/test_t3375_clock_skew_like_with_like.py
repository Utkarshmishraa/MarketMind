"""T-3375 (board review 12 Nov 2026): a quiet minute closes 2 s after the minute by the LOCAL clock
(``sessions.close_grace_seconds``), but the clock-skew alarm tripped only at 15 s, so a host clock 3-14 s fast closed every
quiet minute before its last ticks arrived (dropped as late ticks, counted nowhere) with nothing turning red. Now the
alarm compares like with like: the median of local receive minus Kite exchange time against the close grace (fast side)
and ``clock.max_slow_s`` (slow side); the late-tick count is on /health. Fails on the old code (no ``clock_skew_alarm``,
``clock.max_skew_s`` 15: a 5 s skew was READY). Fixed clocks, no network, no Kite, no orders."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from collector import config
from collector.bars import BarBuilder
from collector.health import build_health, clock_skew_alarm, late_ticks_view
from collector.types import Tick

UTC = timezone.utc
MINUTE = datetime(2026, 11, 12, 5, 0, tzinfo=UTC)          # Thu 12 Nov 10:30 IST, continuous session


def _cfg():
    raw = config.load_config().as_dict()
    raw["enabled"] = True
    return config.parse_config(raw)


def _health(cfg, skew):
    return build_health(cfg=cfg, packages={p: "1" for p in ("pyarrow", "polars", "duckdb", "numba")},
                        universe_error=None, config_error=None, session_open=False, collector=None, signals={},
                        cpu_guard={"ok": True}, warmup={"state": "done"}, disk={"low": False}, clock_skew_s=skew,
                        indicator_backend="fixture", store_error=None, gateway={})


def test_the_config_has_the_slow_limit_and_the_two_second_grace():
    cfg = _cfg()
    assert cfg.sessions.close_grace_seconds == 2 and cfg.clock.max_slow_s == 15
    assert "max_skew_s" not in config.load_config().as_dict()["clock"]


def test_the_measured_normal_delivery_never_alarms():
    cfg = _cfg()
    for skew in (0.37, 0.77, 1.31, 2.0, -0.39, -14.0, None):   # 6-13 Nov medians and 99th percentiles; the bounds
        assert clock_skew_alarm(skew, cfg) is False, skew
    assert _health(cfg, 0.77)["status"] == "READY"


def test_a_host_clock_ahead_of_the_close_grace_alarms_and_holds_signals():
    cfg = _cfg()
    assert clock_skew_alarm(2.5, cfg) and clock_skew_alarm(5.0, cfg) and clock_skew_alarm(-16.0, cfg)
    h = _health(cfg, 5.0)
    assert h["status"] == "DEGRADED" and "CLOCK_SKEW" in h["reason"]


def test_five_seconds_fast_loses_the_minutes_last_tick_and_raises_the_alarm():
    """The proof the review asked for: host clock 5 s fast, the minute closes on the local clock, its last tick is late."""
    cfg = _cfg()
    fast = timedelta(seconds=5)
    b = BarBuilder("AAA", cfg.sessions.close_grace_seconds)
    first = MINUTE + timedelta(seconds=10)
    b.on_tick(Tick(1, "AAA", first, first + timedelta(seconds=0.5) + fast, 100.0, 1000, 1, 99.0))
    last = MINUTE + timedelta(seconds=59)
    arrives = last + timedelta(seconds=0.5) + fast                  # local receive time of the minute's last tick
    assert b.flush(MINUTE + timedelta(minutes=1, seconds=2)) != []   # local now = minute end + grace: closed
    assert arrives > MINUTE + timedelta(minutes=1, seconds=2)
    b.on_tick(Tick(1, "AAA", last, arrives, 101.0, 1100, 1, 99.0))
    assert b.late_ticks == 1
    skew = (arrives - last).total_seconds()                          # what the engine measures for that tick
    assert clock_skew_alarm(skew, cfg) is True


def test_late_ticks_are_counted_per_symbol_on_health():
    a, b, c = BarBuilder("AAA"), BarBuilder("BBB"), BarBuilder("AAA-FUT")
    a.late_ticks, b.late_ticks, c.late_ticks = 3, 7, 0
    view = late_ticks_view([a, None, b, c])
    assert view == {"total": 10, "top": [{"symbol": "BBB", "count": 7}, {"symbol": "AAA", "count": 3}]}
    assert late_ticks_view([]) == {"total": 0, "top": []}
