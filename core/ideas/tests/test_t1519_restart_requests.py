"""T-1519: POST /api/ideas/system/restart only records ONE validated request file for the host watchdog.

The app-wide service-token guard (T-1190) refuses it without the token; the name must be in the allow-list the watchdog
published (restarts.json, from deploy/docker/services.json); one request waits at a time; the hourly budget holds.
Fixed clock, temporary folders, no Docker.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.observability.service_token import HEADER, install_service_token_guard
from shared.observability.tests.service_token_sweep import _walk
from ideas import api
from ideas.service_restart import RestartRequests, build_router
from ideas.tests.test_runtime import make_settings

NOW = datetime(2026, 10, 22, 13, 30, tzinfo=timezone.utc)   # 19:00 IST
TOKEN = "t" * 64
SERVICES = [{"name": n, "capture": n in ("collector", "jobs"), "tier": 1, "cost": f"{n} cost", "session_guarded": False,
             "command": f"docker restart marketmind-prod-{n}", "watchdog_saw": ""}
            for n in ("web", "broker", "ideas", "trades", "market-data", "collector", "jobs")]


def publish(state, *, checked=NOW, results=(), budget=2):
    state.mkdir(parents=True, exist_ok=True)
    (state / "restarts.json").write_text(json.dumps({
        "schema": "mm.owner_restarts.v1", "checked_at": checked.isoformat(), "interval_seconds": 60,
        "services": SERVICES, "rules": {"budget_per_hour": budget, "freeze_ist": "08:15-15:45", "in_session_now": False},
        "results": list(results)}), encoding="utf-8")


@pytest.fixture
def env(tmp_path, monkeypatch):
    token = tmp_path / "secrets" / "service-token"
    token.parent.mkdir()
    token.write_text(TOKEN, encoding="utf-8")
    monkeypatch.setenv("MARKETMIND_SERVICE_TOKEN_FILE", str(token))
    state, requests = tmp_path / "watchdog", tmp_path / "restart-requests"
    publish(state)
    app = FastAPI()
    install_service_token_guard(app, "ideas")
    app.include_router(build_router(RestartRequests(state, requests, now=lambda: NOW)))
    return {"client": TestClient(app), "state": state, "requests": requests}


def post(env, body, token=TOKEN):
    headers = {HEADER: token} if token else {}
    return env["client"].post("/api/ideas/system/restart", json=body, headers=headers)


def test_missing_or_wrong_token_is_refused_before_anything_is_written(env):
    for token in ("", "wrong"):
        r = post(env, {"service": "trades", "reason": "card shows FAULT"}, token=token)
        assert r.status_code == 401 and r.json() == {"detail": "service token required"}
    assert not (env["requests"] / "pending.json").exists()


def test_a_valid_request_writes_one_pending_file_and_reads_back(env):
    r = post(env, {"service": "trades", "reason": "card shows FAULT\n  since 18:50", "confirm_in_session": False})
    assert r.status_code == 202, r.text
    body = json.loads((env["requests"] / "pending.json").read_text(encoding="utf-8"))
    assert set(body) == {"id", "service", "reason", "confirm_in_session", "requested_at"}
    assert body["service"] == "trades" and body["reason"] == "card shows FAULT since 18:50" and len(body["id"]) == 16
    assert body["requested_at"] == NOW.isoformat() and r.json()["request"]["id"] == body["id"]
    view = env["client"].get("/api/ideas/system/restart").json()
    assert view["available"] is True and view["pending"]["service"] == "trades"
    assert [s["name"] for s in view["services"]][:2] == ["web", "broker"]
    assert list(env["requests"].iterdir()) == [env["requests"] / "pending.json"]   # no temp file left


@pytest.mark.parametrize("body, code, words", [
    ({"service": "postgres", "reason": "x" * 10}, 422, "unknown service"),
    ({"service": "trades; docker rm -f x", "reason": "x" * 10}, 422, "unknown service"),
    ({"service": ["trades"], "reason": "x" * 10}, 422, "unknown service"),
    ({"service": "trades"}, 422, "reason is required"),
    ({"service": "trades", "reason": "x" * 201}, 422, "reason is required"),
    ({"service": "trades", "reason": "card FAULT", "confirm_in_session": "yes"}, 422, "true or false"),
    ([], 422, "JSON object"),
])
def test_invalid_requests_are_refused(env, body, code, words):
    r = post(env, body)
    assert r.status_code == code and words in r.json()["detail"]
    assert not (env["requests"] / "pending.json").exists()


def test_one_request_at_a_time(env):
    assert post(env, {"service": "trades", "reason": "card FAULT"}).status_code == 202
    r = post(env, {"service": "broker", "reason": "card FAULT"})
    assert r.status_code == 409 and "trades is waiting" in r.json()["detail"]


def test_hourly_budget_from_the_watchdog_results(env):
    done = lambda minutes, svc="trades", outcome="done": {"service": svc, "outcome": outcome,
                                                          "decided_at": (NOW - timedelta(minutes=minutes)).isoformat()}
    publish(env["state"], results=[done(10), done(40, outcome="failed"), done(5, "broker"), done(20, outcome="refused")])
    r = post(env, {"service": "trades", "reason": "card FAULT"})
    assert r.status_code == 429 and "2 owner restarts of trades in the last hour (limit 2)" in r.json()["detail"]
    publish(env["state"], results=[done(10), done(70)])           # one left the hour
    assert post(env, {"service": "trades", "reason": "card FAULT"}).status_code == 202


def test_no_or_stale_watchdog_means_no_request(env):
    (env["state"] / "restarts.json").unlink()
    r = post(env, {"service": "trades", "reason": "card FAULT"})
    assert r.status_code == 503 and "has not published" in r.json()["detail"]
    publish(env["state"], checked=NOW - timedelta(minutes=11))
    r = post(env, {"service": "trades", "reason": "card FAULT"})
    assert r.status_code == 503 and "run the command by hand" in r.json()["detail"]
    view = env["client"].get("/api/ideas/system/restart").json()
    assert view["available"] is False and view["services"]       # the commands are still shown
    assert not (env["requests"] / "pending.json").exists()


def test_not_configured_machine_answers_unavailable(tmp_path):
    view = RestartRequests(None, None, now=lambda: NOW).view()
    assert view["available"] is False and "not configured" in view["unavailable_reason"]


def test_the_decisions_app_serves_it_behind_the_token_guard(tmp_path, monkeypatch):
    monkeypatch.delenv("MARKETMIND_SERVICE_TOKEN_FILE", raising=False)
    app = api.create_app(make_settings(tmp_path / "o.sqlite3"))
    paths = {(path, m) for methods, path in _walk(app.routes) for m in methods}
    assert ("/api/ideas/system/restart", "POST") in paths and ("/api/ideas/system/restart", "GET") in paths
    client = TestClient(app)   # no lifespan: the guard is middleware and refuses before any route code runs
    assert client.post("/api/ideas/system/restart", json={"service": "trades", "reason": "x"}).status_code == 401
