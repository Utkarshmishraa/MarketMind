"""T-3142: the session answer's schedule block carries what the web's live candle anchors on (web components/chart/
live-candle.js sessionOpenEpoch): the day, its state, verified, and the CM_CAS continuous open, the same open as the bar grid
(shared.session.grid_open). Fixed clock; the real session_schedule.yaml (NSE-MUHURAT-2026: NSE/FAOP/76940, NSE/CMTR/76941)."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

import shared.session
from ideas import session_mode
from ideas.session import IST, MarketSessionEngine


@pytest.mark.parametrize("day, at, opened", [
    (date(2026, 11, 8), time(14, 30), "14:20"),   # Muhurat, a Sunday
    (date(2026, 11, 6), time(10, 0), "09:15"),    # a normal Friday
])
def test_answer_names_the_days_open(day, at, opened):
    answer = session_mode.mode(MarketSessionEngine(), datetime.combine(day, at, IST))
    block = answer["schedule"]
    assert (block["date"], block["state"], block["verified"]) == (day.isoformat(), "OPEN", True)
    assert block["segments"]["CM_CAS"]["continuous"][0] == opened
    assert shared.session.grid_open(day).strftime("%H:%M") == opened


def test_an_uncovered_day_is_not_verified():
    far = datetime(2031, 6, 2, 10, 0, tzinfo=IST)
    block = session_mode.mode(MarketSessionEngine(), far)["schedule"]
    assert block["verified"] is False and block["state"] != "OPEN"
