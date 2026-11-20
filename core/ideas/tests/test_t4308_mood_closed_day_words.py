"""T-4308 item 3 (live review 20 Nov 2026, market closed): the market mood said 'India VIX 16.11, rising 3.47 % today' on a
Friday 04:05 about Thursday's session. Off-market the change is named by the session day and in the past tense; in session
it stays 'today'. Fixed clock, no network."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from ideas import clock as clk
from ideas.mood import config as mood_config
from ideas.mood import parts as P
from ideas.mood.service import MoodService
from ideas.session import IST

CFG = mood_config.load()
VIX = {"current": 16.11, "percent_change": 3.47}


def test_the_vix_line_names_the_session_day_when_the_market_is_closed():
    reason = P.volatility(VIX, CFG, closed_on="Thu")["reason"]
    assert reason == "India VIX 16.11, rose 3.47 % on Thu"
    assert P.volatility({**VIX, "percent_change": -1.0}, CFG, closed_on="Thu")["reason"].endswith("fell 1 % on Thu")


def test_the_vix_line_in_session_still_says_today():
    assert P.volatility(VIX, CFG)["reason"] == "India VIX 16.11, rising 3.47 % today"


def test_the_service_names_the_last_session_only_off_market(monkeypatch):
    read = datetime(2026, 11, 19, 15, 40, tzinfo=IST)
    stub = SimpleNamespace(_fetched={"indices": read})
    monkeypatch.setattr(clk, "now", lambda *a, **k: datetime(2026, 11, 20, 4, 5, tzinfo=IST))
    assert MoodService._closed_on(stub, "indices") == "Thu"
    monkeypatch.setattr(clk, "now", lambda *a, **k: datetime(2026, 11, 19, 11, 0, tzinfo=IST))
    assert MoodService._closed_on(stub, "indices") is None
