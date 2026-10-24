"""T-1652 / G9: the watchdog's change freeze (freeze_now) and market-hours AI load (warm_step / ai_warm_decision) ask the
one hold rule (scripts/mm_policy.py day_window over the one schedule reader), so the cited Diwali Muhurat session on
Sun 8 Nov 2026 (14:05-15:50, cash open 14:20; NSE/FAOP/76940, NSE/CMTR/76941) is frozen from 13:20 (the regular 60 min
lead) and warmed from 14:00 (20 min before the open) to 15:50, and the load tells AIAD that end
(`ai-router warm --until 15:50`). Fixed clocks against the REAL schedule files. Fails on the old watchdog: freeze and
warm used only the bare span 14:05-15:50 (no lead before the pre-open) and the load sent no end, so AIAD kept its idle
30 min keep-alive on a Sunday and the watchdog reloaded the model every 10 minutes."""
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
    return wd.freeze_now(at(day, hm), CONF, lambda: SCHEDULE)["held"]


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


def test_muhurat_sunday_is_frozen_with_its_lead_and_warmed_to_its_end():
    assert freeze("2026-11-08", "13:20") is True and freeze("2026-11-08", "14:04") is True   # lead before the pre-open
    assert freeze("2026-11-08", "15:49") is True                                              # whole span, past 15:45
    out, calls = warm("2026-11-08", "14:00")
    assert out["action"] == "warm" and calls == [("exec", "marketmind-prod-ai", "ai-router", "warm", "--until", "15:50")]


def test_muhurat_sunday_outside_its_freeze_is_free():
    for hm in ("10:00", "13:19", "15:50", "16:00"):
        assert freeze("2026-11-08", hm) is False, hm
    for hm in ("10:00", "13:59", "15:50", "16:00"):
        out, calls = warm("2026-11-08", hm)
        assert out == {"action": "none", "reason": "outside the market window"} and calls == [], hm


def test_monday_9_nov_keeps_the_regular_window():
    assert freeze("2026-11-09", "10:00") is True and freeze("2026-11-09", "16:00") is False
    out, calls = warm("2026-11-09", "10:00")
    assert out["action"] == "warm" and calls == [("exec", "marketmind-prod-ai", "ai-router", "warm", "--until", "15:45")]
    out, calls = warm("2026-11-09", "16:00")
    assert out["action"] == "none" and calls == []


def test_holiday_tuesday_10_nov_is_not_frozen():
    assert freeze("2026-11-10", "10:00") is False
    assert warm("2026-11-10", "10:00")[0]["reason"] == "not a trading day"


def test_unknown_day_is_frozen_but_never_warmed():
    assert freeze("2027-01-04", "10:00") is True                    # no 2027 calendar yet: fail safe
    out, calls = warm("2027-01-04", "10:00")
    assert out["reason"] == "day not verified (UNKNOWN)" and calls == []


def test_unreadable_calendar_holds_every_weekday_whole():
    assert wd.freeze_now(at("2026-11-09", "10:00"), CONF, lambda: None)["held"] is True
    assert wd.freeze_now(at("2026-11-09", "20:00"), CONF, lambda: None)["held"] is True
    assert wd.freeze_now(at("2026-11-08", "14:30"), CONF, lambda: None)["held"] is False   # a Sunday
