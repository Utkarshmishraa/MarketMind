"""T-213 / F11: Insight data /health names the Kite token state from the last Kite call (SIMULATED Kite)."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

import insight_data.api as insight_api
from insight_data.chain import InsightData
from insight_data.kite import KiteError
from market_contracts.kite_session import read_session_credentials
from insight_data.snapshots import SnapshotStore


class ScriptedKite:
    """SIMULATED Kite client: each quote() call answers with the next scripted outcome."""

    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), 0
        self.last_error, self.last_ok_at = None, None

    async def quote(self, names):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        if outcome == "expired":
            self.last_error = "Kite session expired: log in again from MIA Settings"
            raise KiteError(self.last_error, "TOKEN_EXPIRED")
        if outcome == "down":
            self.last_error = "Kite request failed: ConnectError"
            raise KiteError(self.last_error, "DISCONNECTED")
        self.last_error, self.last_ok_at = None, time.time()
        return {}


def _client(tmp_path, kite, monkeypatch, token="token-a"):
    monkeypatch.setattr(insight_api, "read_session_credentials", lambda: ("key", token() if callable(token) else token))
    app = insight_api.create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False)
    return TestClient(app)


def test_expired_token_is_not_reported_as_logged_in(tmp_path, monkeypatch):
    kite = ScriptedKite(["expired"])
    body = _client(tmp_path, kite, monkeypatch).get("/health").json()
    assert body["kite_token_state"] == "EXPIRED" and body["kite_logged_in"] is False
    assert body["status"] == "degraded" and body["kite_token_present"] is True
    assert "log in again" in body["kite_token_detail"]


def test_expired_state_from_last_call_is_verified_once_per_token(tmp_path, monkeypatch):
    kite = ScriptedKite(["expired", "ok"])
    current = {"token": "token-a"}
    client = _client(tmp_path, kite, monkeypatch, token=lambda: current["token"])
    assert client.get("/health").json()["kite_token_state"] == "EXPIRED"
    assert client.get("/health").json()["kite_token_state"] == "EXPIRED"
    assert kite.calls == 1                      # same token: no further Kite calls from /health
    current["token"] = "token-b"                # a new login replaced the session file
    body = client.get("/health").json()
    assert body["kite_token_state"] == "VALID" and body["kite_logged_in"] is True and body["status"] == "ok"
    assert kite.calls == 2


def test_network_failure_is_not_called_expired(tmp_path, monkeypatch):
    kite = ScriptedKite(["down"])
    body = _client(tmp_path, kite, monkeypatch).get("/health").json()
    assert body["kite_token_state"] == "UNREACHABLE" and body["kite_logged_in"] is False


def test_no_token_is_named(tmp_path, monkeypatch):
    kite = ScriptedKite([])
    body = _client(tmp_path, kite, monkeypatch, token=None).get("/health").json()
    assert body["kite_token_state"] == "NOT_LOGGED_IN" and body["kite_token_present"] is False
    assert kite.calls == 0


def test_success_before_the_daily_reset_does_not_count():
    from datetime import datetime
    kite = ScriptedKite([])
    kite.last_ok_at = time.time() - 26 * 3600     # yesterday's session
    assert insight_api.kite_token_state(kite, True)[0] == "UNVERIFIED"
    assert insight_api.kite_reset_day(datetime(2026, 10, 5, 5, 59, tzinfo=insight_api.IST)) == "2026-10-04"
    assert insight_api.kite_reset_day(datetime(2026, 10, 5, 6, 0, tzinfo=insight_api.IST)) == "2026-10-05"


def test_kite_credentials_read_the_dedicated_session_file(tmp_path, monkeypatch):
    session = tmp_path / "session.env"
    session.write_text("ZERODHA_API_KEY=fake-key\nZERODHA_ACCESS_TOKEN=fake-token\n", encoding="utf-8")
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(session))
    monkeypatch.delenv("ZERODHA_API_KEY", raising=False)
    monkeypatch.delenv("ZERODHA_ACCESS_TOKEN", raising=False)

    assert read_session_credentials() == ("fake-key", "fake-token")
