"""T-1652 / G9: the watchdog's change freeze (freeze_now) asks the one hold rule (scripts/mm_policy.py day_window over
the one schedule reader), so the cited Diwali Muhurat session on Sun 8 Nov 2026 (14:05-15:50; NSE/FAOP/76940,
NSE/CMTR/76941) is frozen from 13:20 (the regular 60 min lead). Fixed clocks against the REAL schedule files."""
import importlib.util
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("docker_watchdog_t1652", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wd)

SCHEDULE = wd._load_schedule()
CONF = wd.POLICY.load_conf()


def at(day: str, hm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hm}:00+05:30")


def freeze(day: str, hm: str) -> bool:
    return wd.freeze_now(at(day, hm), CONF, lambda: SCHEDULE)["held"]


def test_the_real_reader_serves_muhurat():
    assert SCHEDULE is not None
    assert SCHEDULE.session_span(at("2026-11-08", "00:00").date()) is not None


def test_saturday_7_nov_is_not_frozen():
    for hm in ("10:00", "14:30", "15:47"):
        assert freeze("2026-11-07", hm) is False, hm


def test_muhurat_sunday_is_frozen_with_its_lead_to_its_end():
    assert freeze("2026-11-08", "13:20") is True and freeze("2026-11-08", "14:04") is True   # lead before the pre-open
    assert freeze("2026-11-08", "15:49") is True                                              # whole span, past 15:45
    for hm in ("10:00", "13:19", "15:50", "16:00"):
        assert freeze("2026-11-08", hm) is False, hm


def test_monday_9_nov_keeps_the_regular_window_and_the_holiday_is_free():
    assert freeze("2026-11-09", "10:00") is True and freeze("2026-11-09", "16:00") is False
    assert freeze("2026-11-10", "10:00") is False
    assert freeze("2027-01-04", "10:00") is True                    # no 2027 calendar yet: fail safe


def test_unreadable_calendar_holds_every_weekday_whole():
    assert wd.freeze_now(at("2026-11-09", "10:00"), CONF, lambda: None)["held"] is True
    assert wd.freeze_now(at("2026-11-09", "20:00"), CONF, lambda: None)["held"] is True
    assert wd.freeze_now(at("2026-11-08", "14:30"), CONF, lambda: None)["held"] is False   # a Sunday
