"""T-914 (owner 17 Oct 2026): a successful Kite login asks the Tracker for one positions read at once; a Tracker that is
down or refuses never fails the login, and the request carries no credentials."""
from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.services import kite_auth_service as kas  # noqa: E402

FAKE_KEY, FAKE_SECRET, FAKE_TOKEN = "fixturekey1", "fixture-secret-1", "fixture-access-token-1"


class _Inline:
    """threading.Thread stand-in that runs the target at start(), so the test sees the request deterministically."""

    def __init__(self, target, args=(), name=None, daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


@pytest.fixture
def login(monkeypatch, tmp_path):
    env_local = tmp_path / ".env.local"
    env_local.write_text(f"ZERODHA_API_KEY={FAKE_KEY}\nZERODHA_API_SECRET={FAKE_SECRET}\n", encoding="utf-8")
    monkeypatch.setattr(kas, "_ENV_LOCAL", env_local)
    monkeypatch.setattr(kas, "verify_token", lambda: False)   # the old token expired (the 10:52 failure)
    monkeypatch.setattr(kas, "sync_insight_kite_session", lambda: None)
    for name in ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_API_SECRET",
                 "KITE_ACCESS_TOKEN", "ZERODHA_LOGIN_AT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ENABLE_TRACKER_LOGIN_SYNC", "1")
    monkeypatch.setenv("TRADE_TRACKER_URL", "http://tracker:8002")
    monkeypatch.setattr(kas.httpx, "post", lambda *a, **k: httpx.Response(
        200, json={"status": "success", "data": {"access_token": FAKE_TOKEN, "user_id": "AB1234", "user_name": "T"}},
        request=httpx.Request("POST", kas._KITE_TOKEN_URL)))
    monkeypatch.setattr(kas.threading, "Thread", _Inline)
    seen: list[httpx.Request] = []
    state = {"tracker": lambda request: httpx.Response(202, json={"status": "QUEUED"})}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return state["tracker"](request)

    real_client = httpx.Client
    monkeypatch.setattr(kas.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    return seen, state


def test_t914_login_sends_exactly_one_tracker_sync_request_without_credentials(login):
    seen, _ = login
    result = kas.exchange_request_token(FAKE_KEY, FAKE_SECRET, "fixture-request-token")
    assert result["connected"] is True and result["already_connected"] is False
    assert [(r.method, str(r.url)) for r in seen] == [("POST", "http://tracker:8002/api/tracker/personal/sync-request")]
    sent = seen[0]
    assert sent.content == b""
    blob = (str(sent.url) + str(dict(sent.headers))).lower()
    assert all(secret.lower() not in blob for secret in (FAKE_KEY, FAKE_SECRET, FAKE_TOKEN))


def test_t914_saved_secret_completion_also_nudges_the_tracker_once(login):
    seen, _ = login
    assert kas.exchange_request_token_with_saved_secret("fixture-request-token")["connected"] is True
    assert len(seen) == 1


@pytest.mark.parametrize("failure", ["refused", "error_status"])
def test_t914_a_tracker_failure_never_fails_the_login(login, failure, caplog):
    seen, state = login

    def tracker(request):
        if failure == "refused":
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(500, json={"detail": "boom"})
    state["tracker"] = tracker
    result = kas.exchange_request_token(FAKE_KEY, FAKE_SECRET, "fixture-request-token")
    assert result["connected"] is True and len(seen) == 1
    assert any(r.message.startswith("tracker_login_sync_") for r in caplog.records)


def test_t914_reused_token_sends_no_tracker_request(login, monkeypatch):
    seen, _ = login
    (kas._ENV_LOCAL).write_text(f"ZERODHA_API_KEY={FAKE_KEY}\nZERODHA_ACCESS_TOKEN={FAKE_TOKEN}\n", encoding="utf-8")
    monkeypatch.setattr(kas, "verify_token", lambda: True)
    monkeypatch.setattr(kas, "get_status", lambda: {"connected": True})
    assert kas.exchange_request_token(FAKE_KEY, FAKE_SECRET, "fixture-request-token")["already_connected"] is True
    assert seen == []


def test_t914_switch_off_sends_nothing(login, monkeypatch):
    seen, _ = login
    monkeypatch.setenv("ENABLE_TRACKER_LOGIN_SYNC", "0")
    assert kas.exchange_request_token(FAKE_KEY, FAKE_SECRET, "fixture-request-token")["connected"] is True
    assert seen == []
