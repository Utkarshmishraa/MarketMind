"""User decisions 8 Oct 2026 (market expert panel Q4): GET /api/ideas/desk/day-policy (ideas/desk_day.py).

SIMULATED scans and config files only. The new-idea sound policy comes from alerts.yaml; the ranked shortlist is the latest
daily scan cut to ideas.yaml ranking.top_n; the calendar is market_calendar.json. Read-only: nothing is written.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import desk_day

IST_1100 = datetime(2026, 10, 8, 5, 30, tzinfo=timezone.utc)   # Thu 8 Oct 2026 11:00 IST
CONFIG = Path(desk_day.__file__).resolve().parents[1] / "config"


def scan(as_of: str, buy: int = 8, sell: int = 3) -> dict:
    rows = lambda side, n: [{"symbol": f"{side}{i}", "rank": i, "score": 90 - i} for i in range(1, n + 1)]  # noqa: E731
    return {"scan_id": "s1", "as_of": as_of, "buy": rows("B", buy), "sell": rows("S", sell)}


class Store:
    def __init__(self, latest):
        self.latest = latest

    def latest_scan(self):
        return self.latest


class Engine:
    def is_market_open_today(self, day):
        return True

    def trading_day(self, day):
        return True

    def current_session(self, now):
        return "ACTIVE"

    def calendar_verified(self, day):
        return True


def test_calendar_and_router(tmp_path):
    cal = desk_day.load_calendar()
    assert cal["available"] is True and "2026-10-20" in cal["holidays"] and cal["verified_on"]
    assert desk_day.load_calendar(tmp_path / "missing.json")["available"] is False
    body = desk_day.build_policy(Store(scan("2026-10-07")), IST_1100, engine_factory=Engine)
    assert body["today"] == "2026-10-08"
    assert "new_idea_sound" not in body and "ranking" not in body   # T-3092: the sound policy and its ranking are deleted
    assert body["session"]["trading_day"] is True
    app = FastAPI()
    app.include_router(desk_day.build_router(Store(scan("2026-10-07"))))
    r = TestClient(app).get("/api/ideas/desk/day-policy")
    assert r.status_code == 200
    data = r.json()
    assert data["calendar"]["source"] == "config/market_calendar.json"
