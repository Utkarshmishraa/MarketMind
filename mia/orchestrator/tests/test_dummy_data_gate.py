"""8 Oct 2026 (live-demo rule): no TEST / replay / demo data on any screen while the market is live.

TEST mode stays available outside market hours, clearly labelled; during the session (pre-open to the F&O close, or an
unverified session) /test-mode reports it unavailable with a reason and every replay data route refuses (HTTP 403)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from orchestrator import test_mode
from orchestrator.api import create_app
from orchestrator.session import MarketSession
from orchestrator.tests.test_runtime import make_settings


class _Engine:
    def __init__(self, session):
        self.session = session

    def current_session(self, now):
        return self.session

    def is_market_open_today(self, day):
        return day.weekday() < 5


def _settings(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text("test_mode:\n  enabled: true\n  label: \"TEST / HISTORICAL REPLAY\"\n"
                    "  database: replay.sqlite3\nreplay:\n  default_sessions: [\"2026-10-07\"]\n", encoding="utf-8")
    return path


def test_status_is_unavailable_with_a_reason_while_the_market_is_live(tmp_path, monkeypatch):
    monkeypatch.delenv("MIA_TEST_MODE", raising=False)
    path = _settings(tmp_path)
    for live in (MarketSession.PRE_MARKET, MarketSession.ACTIVE, MarketSession.CLOSING_AUCTION, MarketSession.UNKNOWN):
        st = test_mode.status(path=path, session_engine=_Engine(live))
        assert st["available"] is False and st["active"] is False and st["market_live"] is True
        assert st["reason"] == "MARKET_SESSION_LIVE" and "market session is live" in st["disabled_reason"]
    for closed in (MarketSession.CLOSED, MarketSession.POST_MARKET, MarketSession.HOLIDAY):
        st = test_mode.status(path=path, session_engine=_Engine(closed))
        assert st["available"] is True and st["market_live"] is False and st["disabled_reason"] is None
        assert st["label"] == "TEST / HISTORICAL REPLAY"


def _client(tmp_path, monkeypatch, session):
    path = _settings(tmp_path)
    real = test_mode.status
    monkeypatch.setattr(test_mode, "status", lambda *a, **k: real(path=path, session_engine=_Engine(session)))
    return TestClient(create_app(make_settings(tmp_path / "o.sqlite3", insight=False)))


TEST_ROUTES = ("/api/orchestrator/test-day/runs",)
# T-1851: the old shared TEST store is retired: mode=replay is refused in and out of the session (TEST rows: day runs)
RETIRED_REPLAY_ROUTES = ("/api/orchestrator/inbox?mode=replay&view=queue&limit=5", "/api/orchestrator/inbox?mode=replay",
                         "/api/orchestrator/ideas?mode=replay&limit=2")


def test_test_routes_refuse_during_the_session(tmp_path, monkeypatch):
    monkeypatch.delenv("MIA_TEST_MODE", raising=False)
    with _client(tmp_path, monkeypatch, MarketSession.ACTIVE) as c:
        assert c.get("/api/orchestrator/test-mode").json()["available"] is False
        for url in TEST_ROUTES:
            r = c.get(url)
            assert r.status_code == 403, url
            assert "MARKET_SESSION_LIVE" in r.json()["detail"]
        for url in RETIRED_REPLAY_ROUTES:
            assert c.get(url).status_code == 422, url
        assert c.get("/api/orchestrator/inbox?mode=live&view=queue&limit=5").status_code == 200   # live is untouched


def test_the_retired_replay_store_is_never_served_outside_market_hours(tmp_path, monkeypatch):
    monkeypatch.delenv("MIA_TEST_MODE", raising=False)
    with _client(tmp_path, monkeypatch, MarketSession.CLOSED) as c:
        status = c.get("/api/orchestrator/test-mode").json()
        assert status["available"] is True and status["label"] == "TEST / HISTORICAL REPLAY" and "database" not in status
        for url in RETIRED_REPLAY_ROUTES:
            assert c.get(url).status_code == 422, url
        assert c.get("/api/orchestrator/ideas/x/chart?mode=replay").status_code == 422
        body = c.get("/api/orchestrator/inbox?mode=live&view=queue&limit=5").json()
        assert body["mode"] == "LIVE" and "label" not in body and "forwarding_enabled" not in body   # T-1183
