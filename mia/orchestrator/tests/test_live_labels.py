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


def test_contributors_ranked_by_magnitude_not_alphabetical():
    got = market_status.rank_contributors([
        {"symbol": "A", "net_change": 1.0}, {"symbol": "B", "net_change": -9.0},
        {"symbol": "C", "net_change": 4.0}, {"symbol": "D", "net_change": 0}, {"symbol": "E", "net_change": None}])
    assert [c["symbol"] for c in got["top_contributors"]] == ["B", "C", "A"]
    assert got["contributors_status"] == "RANKED"


def test_zero_or_missing_moves_are_unavailable_not_fabricated():
    got = market_status.rank_contributors([{"symbol": s, "net_change": 0} for s in "ABC"])
    assert got == {"top_contributors": [], "contributors_status": "UNAVAILABLE"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    repo = Repository(tmp_path / "o.sqlite3")
    repo.initialize()
    repo.save_breadth_snapshot({"total": 3, "advancers": 2, "decliners": 1, "breadth_signal": "NEUTRAL",
                                "top_contributors": [{"symbol": "A", "net_change": 0}, {"symbol": "B", "net_change": 0}]})
    repo.save_regime_snapshot({"instrument": "NIFTY", "regime": "TRENDING_BULLISH", "confidence": "STRONG", "trend_score": 3})
    with TestClient(create_app(make_settings(tmp_path / "o.sqlite3"), repo)) as c:
        yield c, monkeypatch


def _clock(monkeypatch, now):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now
    monkeypatch.setattr(market_status, "datetime", Fixed)


def test_endpoints_after_close_say_closed_not_live(client):
    c, mp = client
    _clock(mp, AFTER_CLOSE)
    for path in ("/api/orchestrator/breadth", "/api/orchestrator/market/regime"):
        body = c.get(path).json()
        assert body["status"] == "CLOSED" and body["session"] == "POST_MARKET"
        assert body["as_of"]
    breadth = c.get("/api/orchestrator/breadth").json()
    assert breadth["top_contributors"] == [] and breadth["contributors_status"] == "UNAVAILABLE"
    assert c.get("/api/orchestrator/market/regime").json()["canonical_regime"]["canonical"] == "TREND_UP"
    c.get("/api/orchestrator/signals")  # technical snapshot absent: UNAVAILABLE, never LIVE


def test_unverified_calendar_year_is_never_live(client):
    c, mp = client
    _clock(mp, datetime(2099, 1, 5, 6, 30, tzinfo=timezone.utc))
    assert c.get("/api/orchestrator/breadth").json()["status"] == "STALE"
