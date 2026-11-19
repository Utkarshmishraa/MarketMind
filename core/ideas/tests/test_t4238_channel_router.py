"""T-4238: the thin ideas routes of the channel watch. The owner pairs the extension (the app's OWN local token, made on first use in this service's
data folder; no Telegram credential exists); the extension's two calls need it; the owner's card reads are relayed to ai. Fails on the old
code: the routes did not exist."""
from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import channel_router as cr
from shared.observability.service_token import ENV as SERVICE_ENV, LOOPBACK_WRITE_HEADER, install_service_token_guard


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
    monkeypatch.setenv(SERVICE_ENV, str(secrets / "service-token"))
    monkeypatch.delenv(cr.TOKEN_FILE_ENV, raising=False)
    data = tmp_path / "ideas-data"
    data.mkdir()
    return data


def client(spy, data):
    app = FastAPI()
    app.include_router(cr.build_router(spy, data))
    install_service_token_guard(app, "ideas")
    return TestClient(app)


SVC = {"X-MarketMind-Service-Token": "svc-token"}
OWNER = {**SVC, LOOPBACK_WRITE_HEADER: "1"}          # the web proxy's owner mark
POST = {"post_id": "101", "at": "2026-11-19T09:36:00+05:30", "text": "BUY X"}


def pair(c):
    r = c.post("/api/ideas/channel/pair", headers=OWNER)
    assert r.status_code == 200
    return r.json()["token"]


def test_pairing_makes_the_apps_own_token_once_in_its_data_folder_and_only_for_the_owner(env):
    c = client(Spy(), env)
    # the test client adds the owner mark by default (core/conftest.py); a viewer's request does not carry it
    assert c.post("/api/ideas/channel/pair", headers={**SVC, LOOPBACK_WRITE_HEADER: "0"}).status_code == 403
    assert c.post("/api/ideas/channel/pair").status_code == 401                              # not even the write guard
    assert not (env / "channel-token").exists()
    first = c.post("/api/ideas/channel/pair", headers=OWNER).json()
    assert first["created"] is True and re.fullmatch(r"[0-9a-f]{64}", first["token"]) and (env / "channel-token").read_text(encoding="utf-8") == first["token"]
    assert "not a Telegram credential" in first["note"]
    again = c.post("/api/ideas/channel/pair", headers=OWNER).json()
    assert again == {**first, "created": False}
    rotated = c.post("/api/ideas/channel/pair", headers={**OWNER, "Content-Type": "application/json"}, json={"rotate": True}).json()
    assert rotated["created"] is True and rotated["token"] != first["token"]
    assert c.post("/api/ideas/channel/pair", headers={**OWNER, "Content-Type": "application/json"}, content=b"nope").status_code == 422


def test_the_window_call_needs_the_paired_token(env):
    spy = Spy()
    c = client(spy, env)
    assert c.get("/api/ideas/channel/window", headers={"Authorization": "Bearer anything"}).status_code == 503      # not paired yet
    token = pair(c)
    assert c.get("/api/ideas/channel/window").status_code == 401
    assert c.get("/api/ideas/channel/window", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/api/ideas/channel/window", headers={"Authorization": f"Basic {token}"}).status_code == 401
    assert spy.calls == []
    ok = c.get("/api/ideas/channel/window", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200 and spy.calls == [("GET", "/v1/channel-watch/window", {"who": "extension"}, None)]


def test_before_pairing_every_extension_call_says_to_pair_and_an_empty_file_is_not_a_token(env):
    c = client(Spy(), env)
    for r in (c.get("/api/ideas/channel/window", headers={"Authorization": "Bearer x"}),
              c.post("/api/ideas/channel/ingest", headers={**SVC, "Authorization": "Bearer x"}, json=POST)):
        assert r.status_code == 503 and "Pair the channel extension" in r.json()["detail"]
    (env / "channel-token").write_text("", encoding="utf-8")
    assert c.get("/api/ideas/channel/window", headers={"Authorization": "Bearer x"}).status_code == 503
    assert pair(c)                                                                            # an empty file is replaced on first use


def test_the_ingest_write_needs_both_the_service_token_and_the_paired_token_and_is_relayed_to_ai(env):
    spy = Spy({("POST", "/v1/channel-watch/posts"): (200, {"accepted": True, "kind": "idea"})})
    c = client(spy, env)
    token = pair(c)
    bearer = {"Authorization": f"Bearer {token}"}
    assert c.post("/api/ideas/channel/ingest", headers=bearer, json=POST).status_code == 401           # no service token: the write guard
    assert c.post("/api/ideas/channel/ingest", headers=SVC, json=POST).status_code == 401              # no paired token
    assert spy.calls == []
    r = c.post("/api/ideas/channel/ingest", headers={**SVC, **bearer}, json=POST)
    assert r.status_code == 200 and r.json() == {"accepted": True, "kind": "idea"} and spy.calls == [("POST", "/v1/channel-watch/posts", None, POST)]
    assert c.post("/api/ideas/channel/ingest", headers={**SVC, **bearer}, content=b"not json").status_code == 422
    assert c.post("/api/ideas/channel/ingest", headers={**SVC, **bearer}, json=[1]).status_code == 422


def test_the_token_file_may_be_named_by_the_variable(env, tmp_path, monkeypatch):
    other = tmp_path / "elsewhere"
    monkeypatch.setenv(cr.TOKEN_FILE_ENV, str(other))
    c = client(Spy(), env)
    token = pair(c)
    assert other.read_text(encoding="utf-8") == token and not (env / "channel-token").exists()


def test_the_owners_card_reads_are_relayed_with_their_day(env):
    spy = Spy()
    c = client(spy, env)
    assert c.get("/api/ideas/channel-ideas").status_code == 200 and c.get("/api/ideas/channel-ideas?day=2026-11-19").status_code == 200
    assert c.get("/api/ideas/channel-report?day=2026-11-19").status_code == 200
    assert c.get("/api/ideas/channel-ideas?day=nope").status_code == 422
    assert [(m, p, q) for m, p, q, _ in spy.calls] == [("GET", "/v1/channel-watch/ideas", None), ("GET", "/v1/channel-watch/ideas", {"day": "2026-11-19"}),
                                                       ("GET", "/v1/channel-watch/report", {"day": "2026-11-19"})]


def test_an_ai_that_is_off_or_refuses_is_said_in_words(env):
    off = Spy({("GET", "/v1/channel-watch/ideas"): (503, {"detail": "the AI service is not running"}),
               ("GET", "/v1/channel-watch/report"): (500, {"detail": "boom"})})
    c = client(off, env)
    r = c.get("/api/ideas/channel-ideas")
    assert r.status_code == 503 and r.json()["detail"] == "the AI service is not running"
    assert c.get("/api/ideas/channel-report").status_code == 502


def test_a_missing_ai_client_token_is_a_503_and_no_request_is_sent(monkeypatch):
    import asyncio
    monkeypatch.setattr(cr, "_aiad", lambda: ("http://ai:8766", ""))
    status, body = asyncio.run(cr.ask_ai("GET", "/v1/channel-watch/ideas"))
    assert status == 503 and "no AI client token" in body["detail"]


def test_the_routes_are_the_five_and_none_talks_to_telegram():
    import inspect
    src = inspect.getsource(cr).lower()
    assert "api.telegram.org" not in src and "telethon" not in src and "import telegram" not in src
    paths = {r.path for r in cr.build_router().routes}
    assert paths == {"/api/ideas/channel-ideas", "/api/ideas/channel-report", "/api/ideas/channel/window", "/api/ideas/channel/ingest", "/api/ideas/channel/pair"}
