"""T-3565 (live 14 Nov 2026): on a weekend DATA_READY refused the collector's Saturday instrument list ('expects
Fri 13 Nov, collector holds 2026-11-14'). A list at or after the expected list day (up to today) is current, and
off-session the stage is information. Fixed weekend clock, mocked stream."""
from __future__ import annotations

from datetime import datetime, timezone

from ideas.tests.test_t3509_readiness_stages import PRE_OPEN, WEEKEND, stage, stream, view

AFTER_CLOSE = datetime(2026, 11, 16, 11, 0, tzinfo=timezone.utc)   # Mon 16:30 IST


def test_weekend_saturday_list_is_ready_information():
    data = stage(view(WEEKEND, strm=stream(day="2026-11-14", connected=False, packets=0)), "DATA_READY")
    assert data["ok"] and data["level"] == "info", data
    assert "Sat 14 Nov" in data["words"]


def test_weekend_expected_friday_list_still_ready():
    assert stage(view(WEEKEND, strm=stream(day="2026-11-13", connected=False, packets=0)), "DATA_READY")["ok"]


def test_weekend_older_or_future_list_not_ready_but_information():
    for day in ("2026-11-12", "2026-11-15", "not-a-day"):
        data = stage(view(WEEKEND, strm=stream(day=day, connected=False, packets=0)), "DATA_READY")
        assert not data["ok"] and data["level"] == "info" and "Fri 13 Nov" in data["words"], (day, data)


def test_after_close_a_missing_list_is_information_but_before_the_open_it_acts():
    data = stage(view(AFTER_CLOSE, strm=stream(day="2026-11-13")), "DATA_READY")
    assert not data["ok"] and data["level"] == "info"
    data = stage(view(PRE_OPEN, strm=stream(day="2026-11-13")), "DATA_READY")
    assert not data["ok"] and data["level"] == "act"
