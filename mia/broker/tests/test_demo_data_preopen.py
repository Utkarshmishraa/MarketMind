"""9 Oct 2026 (live demo day): The server served mock F&O analytics at 09:07 IST (pre-open). The exchange pre-open
(09:00-09:15) is part of the session for the no-demo-data rule; early morning before 09:00 is still allowed."""
from datetime import datetime, timedelta, timezone

from src.services import market_state_service as mss

IST = timezone(timedelta(hours=5, minutes=30))


def _at(hh, mm):
    return datetime(2026, 10, 13, hh, mm, tzinfo=IST)   # Tue 13 Oct 2026, a trading day


def test_pre_open_refuses_demo_values():
    ok, why = mss.demo_data_allowed(_at(9, 7))
    assert ok is False and "pre_market" in why


def test_early_morning_still_allows_and_open_refuses():
    assert mss.demo_data_allowed(_at(8, 0))[0] is True
    assert mss.demo_data_allowed(_at(11, 0))[0] is False
