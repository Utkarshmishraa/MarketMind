"""T-282 (FT-13): LIVE only inside the exchange session; contributors ranked by magnitude, never alphabetical."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from orchestrator import market_status
from orchestrator.api import create_app
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings

IN_SESSION = datetime(2026, 10, 6, 6, 30, tzinfo=timezone.utc)     # Tue 12:00 IST
AFTER_CLOSE = datetime(2026, 10, 6, 12, 14, tzinfo=timezone.utc)   # Tue 17:44 IST
SATURDAY = datetime(2026, 10, 10, 6, 30, tzinfo=timezone.utc)
HOLIDAY = datetime(2026, 10, 20, 6, 30, tzinfo=timezone.utc)       # in market_calendar.json holidays


def test_live_only_in_session_with_todays_snapshot():
    got = market_status.data_status("2026-10-06T06:00:00+00:00", IN_SESSION)
    assert got["status"] == "LIVE" and got["as_of"] == "2026-10-06T06:00:00+00:00"


def test_stale_when_snapshot_is_from_an_earlier_session():
    assert market_status.data_status("2026-10-05T09:00:00+00:00", IN_SESSION)["status"] == "STALE"


@pytest.mark.parametrize("now", [AFTER_CLOSE, SATURDAY, HOLIDAY])
def test_closed_outside_session_keeps_snapshot_time(now):
    got = market_status.data_status("2026-10-06T09:55:00+00:00", now)
    assert got["status"] == "CLOSED" and got["as_of"] == "2026-10-06T09:55:00+00:00"


def test_unavailable_without_capture_time_and_stale_when_calendar_unknown():
    assert market_status.data_status(None, IN_SESSION)["status"] == "UNAVAILABLE"
    assert market_status.data_status("2027-01-05T09:00:00+00:00", datetime(2027, 1, 5, 6, 30, tzinfo=timezone.utc))["status"] == "STALE"


@pytest.fixture
def client(tmp_path, monkeypatch):
    repo = Repository(tmp_path / "o.sqlite3")
    repo.initialize()
    repo.save_regime_snapshot({"instrument": "NIFTY", "regime": "TRENDING_BULLISH", "confidence": "STRONG", "trend_score": 3})
    with TestClient(create_app(make_settings(tmp_path / "o.sqlite3"), repo)) as c:
        yield c, monkeypatch


def _clock(monkeypatch, now):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now
    monkeypatch.setattr(market_status, "datetime", Fixed)


def test_regime_after_close_says_closed_not_live(client):
    c, mp = client
    _clock(mp, AFTER_CLOSE)
    body = c.get("/api/orchestrator/market/regime").json()
    assert body["status"] == "CLOSED" and body["session"] == "POST_MARKET" and body["as_of"]
    assert body["canonical_regime"]["canonical"] == "TREND_UP"


def test_unverified_calendar_year_is_never_live(client):
    c, mp = client
    _clock(mp, datetime(2099, 1, 5, 6, 30, tzinfo=timezone.utc))
    assert c.get("/api/orchestrator/market/regime").json()["status"] == "STALE"
