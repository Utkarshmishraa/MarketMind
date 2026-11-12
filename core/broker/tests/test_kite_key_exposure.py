"""T-147 / T-083: the Kite API key and secret never reach the browser in a JSON body.

Fixture values only; no real credentials are read.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from src.controllers import broker_controller  # noqa: E402
from src.services import kite_auth_service as kas  # noqa: E402

FAKE_KEY = "fixturekey123456"
FAKE_SECRET = "fixturesecret987654321"
FAKE_TOKEN = "fixtureaccesstoken"


@pytest.fixture
def client(monkeypatch, tmp_path):
    env_local = tmp_path / ".env.local"
    monkeypatch.setattr(kas, "_ENV_LOCAL", env_local)
    for name in ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN",
                 "KITE_API_KEY", "KITE_API_SECRET", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(kas, "verify_token", lambda: True)
    monkeypatch.setenv("MARKETMIND_ROLE", "live")   # T-490: Kite login routes run only on the live machine
    monkeypatch.setattr(broker_controller, "_facade", lambda: SimpleNamespace(kite_auth_service=kas))
    app = FastAPI()
    app.include_router(broker_controller.router)
    yield TestClient(app, headers={"X-MarketMind-Loopback-Write": "1"}), env_local   # the owner's save (web mark)
    for name in ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def _no_credentials(text: str) -> None:
    assert FAKE_KEY not in text
    assert FAKE_SECRET not in text
    assert FAKE_TOKEN not in text


def test_status_returns_only_a_hint(client):
    http, env_local = client
    env_local.write_text(
        f"ZERODHA_API_KEY={FAKE_KEY}\nZERODHA_API_SECRET={FAKE_SECRET}\nZERODHA_ACCESS_TOKEN={FAKE_TOKEN}\n",
        encoding="utf-8",
    )
    resp = http.get("/kite/status")
    assert resp.status_code == 200
    body = resp.json()
    assert "apiKey" not in body
    assert body["apiKeyHint"] == FAKE_KEY[:4] + "…"
    assert body["hasApiKey"] is True and body["hasApiSecret"] is True
    _no_credentials(resp.text)


def test_already_connected_exchange_does_not_echo_key(client):
    _http, env_local = client
    env_local.write_text(
        f"ZERODHA_API_KEY={FAKE_KEY}\nZERODHA_API_SECRET={FAKE_SECRET}\nZERODHA_ACCESS_TOKEN={FAKE_TOKEN}\n",
        encoding="utf-8",
    )
    result = kas.exchange_request_token(FAKE_KEY, FAKE_SECRET, "fixture-request-token")
    assert result["already_connected"] is True
    _no_credentials(repr(result))


def test_save_credentials_stores_server_side_and_never_echoes(client):
    http, env_local = client
    resp = http.post("/kite/credentials", json={"api_key": FAKE_KEY, "api_secret": FAKE_SECRET})
    assert resp.status_code == 200
    _no_credentials(resp.text)
    assert resp.json()["saved"] is True
    saved = env_local.read_text(encoding="utf-8")
    assert f"ZERODHA_API_KEY={FAKE_KEY}" in saved
    assert f"ZERODHA_API_SECRET={FAKE_SECRET}" in saved
    # The OAuth callback can now complete with the saved secret only.
    assert kas._read_env("ZERODHA_API_SECRET") == FAKE_SECRET


def test_changed_key_drops_previous_access_token(client):
    http, env_local = client
    env_local.write_text(
        f"ZERODHA_API_KEY=oldfixturekey0000\nZERODHA_API_SECRET=oldsecret\nZERODHA_ACCESS_TOKEN={FAKE_TOKEN}\n",
        encoding="utf-8",
    )
    assert http.post("/kite/credentials", json={"api_key": FAKE_KEY, "api_secret": FAKE_SECRET}).status_code == 200
    assert kas._read_env("ZERODHA_ACCESS_TOKEN") == ""


@pytest.mark.parametrize("payload", [
    {"api_key": "", "api_secret": FAKE_SECRET},
    {"api_key": FAKE_KEY, "api_secret": ""},
    {"api_key": "bad\nKEY=x", "api_secret": FAKE_SECRET},
    {"api_key": FAKE_KEY, "api_secret": "has space"},
])
def test_save_credentials_rejects_invalid_values(client, payload):
    http, env_local = client
    resp = http.post("/kite/credentials", json=payload)
    assert resp.status_code == 400
    assert not env_local.exists()


def test_login_redirects_server_side(client):
    http, env_local = client
    env_local.write_text(f"ZERODHA_API_KEY={FAKE_KEY}\nZERODHA_API_SECRET={FAKE_SECRET}\n", encoding="utf-8")
    resp = http.get("/kite/login", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == f"https://kite.zerodha.com/connect/login?api_key={FAKE_KEY}&v=3"
    assert resp.headers["cache-control"] == "no-store"
    _no_credentials(resp.text)


def test_login_without_saved_key_is_409(client):
    http, _env_local = client
    resp = http.get("/kite/login", follow_redirects=False)
    assert resp.status_code == 409


def test_api_key_hint_never_returns_short_keys():
    assert kas.api_key_hint("") == ""
    assert kas.api_key_hint("abc") == "…"
    assert kas.api_key_hint(FAKE_KEY) == "fixt…"


def test_t839_status_gives_the_recorded_login_time_not_the_file_time(client, monkeypatch, tmp_path):
    """T-839: the chip shows when the session was created (ZERODHA_LOGIN_AT, written when a NEW token is saved); the
    file's mtime moved on restarts (16 Oct: 06:12 / 10:09 for a 07:39 login) and is not used. Only a time leaves."""
    import os
    http, env_local = client
    env_local.write_text(
        f"ZERODHA_API_KEY={FAKE_KEY}\nZERODHA_API_SECRET={FAKE_SECRET}\nZERODHA_ACCESS_TOKEN={FAKE_TOKEN}\n",
        encoding="utf-8",
    )
    assert http.get("/kite/status").json()["connectedSince"] is None   # not recorded: unknown, never the mtime
    session = tmp_path / "insight" / "session.env"
    monkeypatch.setenv("INSIGHT_KITE_SESSION_FILE", str(session))
    kas._save_credentials(FAKE_KEY, "fixture-new-token", FAKE_SECRET)   # a new token: the login time is recorded
    body = http.get("/kite/status")
    since = body.json()["connectedSince"]
    assert since and abs(__import__("datetime").datetime.fromisoformat(since).timestamp() - __import__("time").time()) < 60
    assert f"ZERODHA_LOGIN_AT={since}" in session.read_text(encoding="utf-8")   # Insight gets the same time
    before = session.stat().st_mtime_ns
    os.utime(session, ns=(before - 10**9, before - 10**9))
    kas.sync_insight_kite_session()   # a restart re-syncs: unchanged content is not rewritten
    assert session.stat().st_mtime_ns == before - 10**9
    kas._save_credentials(FAKE_KEY, "fixture-new-token", FAKE_SECRET)   # the same token again: same login time
    assert http.get("/kite/status").json()["connectedSince"] == since
    _no_credentials(body.text)


def test_save_credentials_refused_without_the_owners_mark(client):
    """Committee review 13 Nov 2026 (security P1): a save without the web server's owner mark (a viewer's request, or
    any container on the stack) is refused and writes nothing. Old code: saved (HTTP 200)."""
    http, env_local = client
    del http.headers["X-MarketMind-Loopback-Write"]
    for mark in (None, "0", "yes"):
        headers = {"X-MarketMind-Loopback-Write": mark} if mark is not None else {}
        resp = http.post("/kite/credentials", json={"api_key": FAKE_KEY, "api_secret": FAKE_SECRET}, headers=headers)
        assert resp.status_code == 403 and resp.json()["detail"] == "View only from this device"
        _no_credentials(resp.text)
    assert not env_local.exists()
