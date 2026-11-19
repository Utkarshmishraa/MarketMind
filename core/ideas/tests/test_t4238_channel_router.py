"""T-4238: the thin ideas routes of the channel watch. The extension's two calls need the owner's local channel token (a file beside the
service token); the owner's card reads are relayed to ai; nothing here talks to Telegram. Fails on the old code: the routes did not exist."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import channel_router as cr
from shared.observability.service_token import ENV as SERVICE_ENV, install_service_token_guard


class Spy:
    """An ``ask`` that records its calls and answers from a table."""

    def __init__(self, answers=None):
        self.calls, self.answers = [], answers or {}

    async def __call__(self, method, path, *, params=None, body=None):
        self.calls.append((method, path, params, body))
        return self.answers.get((method, path), (200, {"ok": True, "path": path}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    (secrets / "service-token").write_text("svc-token", encoding="utf-8")
    (secrets / "channel-token").write_text("chan-token-123\n", encoding="utf-8")
    monkeypatch.setenv(SERVICE_ENV, str(secrets / "service-token"))
    monkeypatch.delenv(cr.TOKEN_FILE_ENV, raising=False)
    return secrets


def client(spy):
    app = FastAPI()
    app.include_router(cr.build_router(spy))
    install_service_token_guard(app, "ideas")
    return TestClient(app)


GOOD = {"Authorization": "Bearer chan-token-123"}
POST = {"post_id": "101", "at": "2026-11-19T09:36:00+05:30", "text": "BUY X"}


def test_the_token_file_is_found_beside_the_service_token_or_named_by_the_variable(env, tmp_path, monkeypatch):
    assert cr.token_file() == env / "channel-token" and cr.read_token() == "chan-token-123"
    other = tmp_path / "other"
    other.write_text("abc", encoding="utf-8")
    monkeypatch.setenv(cr.TOKEN_FILE_ENV, str(other))
    assert cr.read_token() == "abc"
    monkeypatch.delenv(cr.TOKEN_FILE_ENV)
    monkeypatch.delenv(SERVICE_ENV)
    assert cr.token_file() is None and cr.read_token() == ""


def test_the_window_call_needs_the_channel_token(env):
    spy = Spy()
    c = client(spy)
    assert c.get("/api/ideas/channel/window").status_code == 401
    assert c.get("/api/ideas/channel/window", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/api/ideas/channel/window", headers={"Authorization": "Basic chan-token-123"}).status_code == 401
    assert spy.calls == []
    ok = c.get("/api/ideas/channel/window", headers=GOOD)
    assert ok.status_code == 200 and spy.calls == [("GET", "/v1/channel-watch/window", {"who": "extension"}, None)]


def test_without_a_token_file_every_extension_call_is_503_and_names_the_command(env):
    (env / "channel-token").unlink()
    c = client(Spy())
    for r in (c.get("/api/ideas/channel/window", headers=GOOD), c.post("/api/ideas/channel/ingest", headers={**GOOD, "X-MarketMind-Service-Token": "svc-token"}, json=POST)):
        assert r.status_code == 503 and "scripts/channel_token.py" in r.json()["detail"]
    (env / "channel-token").write_text("", encoding="utf-8")
    assert c.get("/api/ideas/channel/window", headers=GOOD).status_code == 503        # an empty file is not a token


def test_the_ingest_write_needs_both_the_service_token_and_the_channel_token_and_is_relayed_to_ai(env):
    spy = Spy({("POST", "/v1/channel-watch/posts"): (200, {"accepted": True, "kind": "idea"})})
    c = client(spy)
    assert c.post("/api/ideas/channel/ingest", headers=GOOD, json=POST).status_code == 401           # no service token: the write guard
    both = {**GOOD, "X-MarketMind-Service-Token": "svc-token"}
    assert c.post("/api/ideas/channel/ingest", headers={"X-MarketMind-Service-Token": "svc-token"}, json=POST).status_code == 401   # no channel token
    assert spy.calls == []
    r = c.post("/api/ideas/channel/ingest", headers=both, json=POST)
    assert r.status_code == 200 and r.json() == {"accepted": True, "kind": "idea"} and spy.calls == [("POST", "/v1/channel-watch/posts", None, POST)]
    assert c.post("/api/ideas/channel/ingest", headers=both, content=b"not json").status_code == 422
    assert c.post("/api/ideas/channel/ingest", headers=both, json=[1]).status_code == 422


def test_the_owners_card_reads_are_relayed_with_their_day(env):
    spy = Spy()
    c = client(spy)
    assert c.get("/api/ideas/channel-ideas").status_code == 200 and c.get("/api/ideas/channel-ideas?day=2026-11-19").status_code == 200
    assert c.get("/api/ideas/channel-report?day=2026-11-19").status_code == 200
    assert c.get("/api/ideas/channel-ideas?day=nope").status_code == 422
    assert [(m, p, q) for m, p, q, _ in spy.calls] == [("GET", "/v1/channel-watch/ideas", None), ("GET", "/v1/channel-watch/ideas", {"day": "2026-11-19"}),
                                                       ("GET", "/v1/channel-watch/report", {"day": "2026-11-19"})]


def test_an_ai_that_is_off_or_refuses_is_said_in_words(env):
    off = Spy({("GET", "/v1/channel-watch/ideas"): (503, {"detail": "the AI service is not running"}),
               ("GET", "/v1/channel-watch/report"): (500, {"detail": "boom"})})
    c = client(off)
    r = c.get("/api/ideas/channel-ideas")
    assert r.status_code == 503 and r.json()["detail"] == "the AI service is not running"
    assert c.get("/api/ideas/channel-report").status_code == 502


def test_a_missing_ai_client_token_is_a_503_and_no_request_is_sent(env, monkeypatch):
    import asyncio
    monkeypatch.setattr(cr, "_aiad", lambda: ("http://ai:8766", ""))
    status, body = asyncio.run(cr.ask_ai("GET", "/v1/channel-watch/ideas"))
    assert status == 503 and "no AI client token" in body["detail"]


def test_the_ideas_app_serves_the_routes_and_no_route_talks_to_telegram():
    import inspect
    src = inspect.getsource(cr).lower()
    assert "api.telegram.org" not in src and "telethon" not in src and "import telegram" not in src
    paths = {r.path for r in cr.build_router().routes}
    assert paths == {"/api/ideas/channel-ideas", "/api/ideas/channel-report", "/api/ideas/channel/window", "/api/ideas/channel/ingest"}
