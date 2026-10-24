"""T-1652: the watchdog's change freeze (in_freeze) and market-hours AI load (warm_step / ai_warm_decision) take the day
from the one schedule reader (mia/market_schedule.py), so the cited Diwali Muhurat session on Sun 8 Nov 2026 (14:05-15:50,
NSE/FAOP/76940, NSE/CMTR/76941) is frozen and warmed over its own span. Fixed clocks against the REAL schedule files.
Fails on the old watchdog: both returned early on any Saturday/Sunday (weekday rule), so Muhurat was neither frozen nor
warmed, and the 15:45 window end left 15:45-15:50 of the session unprotected."""
import importlib.util
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t1652", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

SCHEDULE = wd._load_schedule()
CONF = wd.POLICY.load_conf()
AI = [{"name": "marketmind-prod-ai", "service": "ai", "status": "running", "health": "healthy"}]
NO_MARKER = ROOT / "tests" / "ops" / "no-such-data-root"


def at(day: str, hm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hm}:00+05:30")


def freeze(day: str, hm: str) -> bool:
    return wd.in_freeze(at(day, hm), CONF, lambda: SCHEDULE)


def warm(day: str, hm: str) -> tuple[dict, list]:
    calls = []

    def docker(*args, timeout=60):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")
    out = wd.warm_step(AI, {}, {}, {}, at(day, hm).timestamp(), dry_run=False, models_fn=lambda: [],
                       schedule_fn=lambda: SCHEDULE, docker=docker, data_root=NO_MARKER)
    return out, calls


def test_the_real_reader_serves_muhurat():
    assert SCHEDULE is not None
    assert SCHEDULE.session_span(at("2026-11-08", "00:00").date()) is not None


def test_saturday_7_nov_is_neither_frozen_nor_warmed():
    for hm in ("10:00", "14:30", "15:47"):
        assert freeze("2026-11-07", hm) is False, hm
        out, calls = warm("2026-11-07", hm)
        assert out["action"] == "none" and calls == [], hm


def test_muhurat_sunday_14_30_is_frozen_and_warmed():
    assert freeze("2026-11-08", "14:30") is True
    assert freeze("2026-11-08", "14:05") is True and freeze("2026-11-08", "15:49") is True   # whole span, past 15:45
    out, calls = warm("2026-11-08", "14:30")
    assert out["action"] == "warm" and calls == [("exec", "marketmind-prod-ai", "ai-router", "warm")]


def test_muhurat_sunday_outside_its_span_is_free():
    for hm in ("10:00", "14:04", "15:50", "16:00"):
        assert freeze("2026-11-08", hm) is False, hm
        out, calls = warm("2026-11-08", hm)
        assert out == {"action": "none", "reason": "outside the market window"} and calls == [], hm


def test_monday_9_nov_keeps_the_regular_window():
    assert freeze("2026-11-09", "10:00") is True and freeze("2026-11-09", "16:00") is False
    out, calls = warm("2026-11-09", "10:00")
    assert out["action"] == "warm" and len(calls) == 1
    out, calls = warm("2026-11-09", "16:00")
    assert out["action"] == "none" and calls == []


def test_holiday_tuesday_10_nov_is_not_frozen():
    assert freeze("2026-11-10", "10:00") is False
    assert warm("2026-11-10", "10:00")[0]["reason"] == "not a trading day"


def test_unreadable_calendar_falls_back_to_weekdays():
    assert wd.in_freeze(at("2026-11-09", "10:00"), CONF, lambda: None) is True
    assert wd.in_freeze(at("2026-11-08", "14:30"), CONF, lambda: None) is False
