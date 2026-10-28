"""Live 24 Oct (Saturday, Kite logged out, deploy 387f5b60): market-data sent the rejected access token to Kite on every
read - 338 Kite calls in 34 min, all HTTP 403, each answer a 503 after 2-5 s in the limiter queue (orchestrator index
strip, market context, server charts) - and the ops board read ~80 % 5xx. A token Kite rejected (403 TokenException) is
not sent again: the same token is answered TOKEN_EXPIRED at once (no Kite call), with Retry-After and the
X-MarketMind-Unavailable: kite-login tag; a new token (a login) is tried at once. SIMULATED Kite only."""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from insight_data import kite as kite_module
from insight_data.kite import KiteClient, KiteError


class Reply:
    def __init__(self, status: int, body: dict):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


TOKEN_REJECTED = Reply(403, {"status": "error", "error_type": "TokenException", "message": "SIMULATED: bad token"})
PERMISSION = Reply(403, {"status": "error", "error_type": "PermissionException", "message": "SIMULATED: no access"})
OK = Reply(200, {"status": "success", "data": {"NSE:INDIA VIX": {"last_price": 12.0}}})


class Transport:
    """SIMULATED Kite: answers the scripted replies in order and counts the calls that reached it."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    async def get(self, url, **kwargs):
        self.calls += 1
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


@pytest.fixture
def kite(monkeypatch, tmp_path):
    token = {"value": "token-a"}
    monkeypatch.setattr(kite_module, "read_session_credentials", lambda: ("key", token["value"]))
    import kite_limiter

    async def no_wait(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", no_wait)

    def make(*replies):
        transport = Transport(*replies)
        client = KiteClient(tmp_path, client=transport)
        return client, transport, token
    return make


def _status(client, call):
    try:
        asyncio.run(call(client))
    except KiteError as exc:
        return exc.status
    return "OK"


def test_a_rejected_token_is_not_sent_to_kite_again(kite):
    client, transport, _ = kite(TOKEN_REJECTED)
    statuses = [_status(client, lambda c: c.quote(["NSE:INDIA VIX"])) for _ in range(5)]
    assert statuses == ["TOKEN_EXPIRED"] * 5
    assert transport.calls == 1                     # old code: 5 calls, each one a limiter slot and a 403
    assert client.rejected_skips == 4 and client.last_error.startswith("Kite session expired")


def test_a_new_token_after_a_login_is_tried_at_once(kite):
    client, transport, token = kite(TOKEN_REJECTED, OK)
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "TOKEN_EXPIRED"
    token["value"] = "token-b"                      # the server wrote the new session on login
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "OK"
    assert transport.calls == 2 and client.last_error is None


def test_the_same_token_is_rechecked_after_the_recheck_window(kite, monkeypatch):
    client, transport, _ = kite(TOKEN_REJECTED, OK)
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "TOKEN_EXPIRED"
    monkeypatch.setattr(kite_module, "REJECTED_TOKEN_RECHECK_S", 0.0)
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "OK"
    assert transport.calls == 2


def test_a_permission_refusal_does_not_block_the_token(kite):
    """403 PermissionException is one endpoint's refusal, not the token: the next read still goes to Kite."""
    client, transport, _ = kite(PERMISSION, OK)
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "REFUSED"
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "OK"
    assert transport.calls == 2


def test_t2064_a_refusal_is_not_reported_as_a_logout(kite, tmp_path):
    """Live 26 Oct 11:28-15:37: 29 single /quote 403s between 200s with the same token were reported 'Kite session
    expired' and answered 503 + Retry-After (log in again) to decisions. A non-token 403 is REFUSED: its own words,
    HTTP 502, no Kite-login tag; the request event names Kite's error type. Old code: TOKEN_EXPIRED / SESSION_EXPIRED."""
    import insight_data.api as insight_api
    from insight_data.chain import InsightData
    from insight_data.snapshots import SnapshotStore

    client, _, _ = kite(PERMISSION)
    seen = []
    client.request_observer = lambda **fields: seen.append(fields)
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "REFUSED"
    assert "session expired" not in client.last_error.lower()
    assert "PermissionException" in client.last_error and "SIMULATED: no access" in client.last_error
    assert seen[0]["status"] == 403 and seen[0]["error_type"] == "PermissionException"

    class Refusing:
        last_error, last_ok_at, rejected_skips = None, None, 0
    app = insight_api.create_app(data=InsightData(Refusing(), ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                 record=False)

    async def refused():
        raise KiteError("Kite refused the request (HTTP 403 PermissionException: SIMULATED)", kite_module.REFUSED)
    app.add_api_route("/simulated/refused", refused)
    with TestClient(app) as http:
        answer = http.get("/simulated/refused")
    assert answer.status_code == 502 and answer.json()["status"] == "REFUSED"
    assert "retry-after" not in answer.headers and "x-marketmind-unavailable" not in answer.headers


def test_t2064_a_token_rejection_is_still_the_session(kite):
    client, _, _ = kite(TOKEN_REJECTED)
    seen = []
    client.request_observer = lambda **fields: seen.append(fields)
    assert _status(client, lambda c: c.quote(["NSE:INDIA VIX"])) == "TOKEN_EXPIRED"
    assert seen[0]["error_type"] == "TokenException"


def test_a_kite_login_answer_says_when_to_ask_again_and_is_tagged(tmp_path, monkeypatch):
    import insight_data.api as insight_api
    from insight_data.chain import InsightData
    from insight_data.snapshots import SnapshotStore

    class Expired:
        last_error, last_ok_at, rejected_skips = None, None, 0
    app = insight_api.create_app(data=InsightData(Expired(), ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False)

    async def expired():
        raise KiteError(kite_module.SESSION_EXPIRED, "TOKEN_EXPIRED")

    async def down():
        raise KiteError("Kite request failed: ConnectError", "DISCONNECTED")
    # fixture routes, added without a decorator (the app-surface inventory counts @app.get declarations)
    app.add_api_route("/simulated/expired", expired)
    app.add_api_route("/simulated/down", down)
    with TestClient(app) as http:
        login, outage = http.get("/simulated/expired"), http.get("/simulated/down")
    assert login.status_code == 503 and login.json()["status"] == "TOKEN_EXPIRED"
    assert login.headers["retry-after"] == "60" and login.headers["x-marketmind-unavailable"] == "kite-login"
    assert outage.status_code == 503 and "x-marketmind-unavailable" not in outage.headers   # a real outage stays a fault
