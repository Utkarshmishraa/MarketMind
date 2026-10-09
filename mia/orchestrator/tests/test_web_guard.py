"""T-089: state-changing requests from foreign sites are refused; normal use is unaffected."""
from pathlib import Path

from fastapi.testclient import TestClient

from market_observability.web_guard import allowed_origins, is_cross_site
from orchestrator import api
from orchestrator.tests.test_runtime import make_settings


def test_rule():
    ok = allowed_origins()
    assert is_cross_site("POST", {"origin": "https://evil.example"}, ok)
    assert is_cross_site("POST", {"origin": "null"}, ok)
    assert is_cross_site("DELETE", {"sec-fetch-site": "cross-site"}, ok)
    assert not is_cross_site("POST", {"origin": "http://127.0.0.1:3000"}, ok)
    assert not is_cross_site("POST", {}, ok)  # server-to-server, curl
    assert not is_cross_site("GET", {"origin": "https://evil.example"}, ok)


def test_local_api_token_protects_mutations_but_not_reads(monkeypatch):
    from fastapi import FastAPI
    from market_observability.web_guard import install_cross_site_guard

    monkeypatch.setenv("MARKETMIND_API_TOKEN", "fixture-api-token")
    monkeypatch.setenv("MARKETMIND_API_TOKEN_REQUIRED", "1")
    app = FastAPI()
    install_cross_site_guard(app, require_api_token=True)
    app.post("/mutate")(lambda: {"ok": True})
    app.get("/read")(lambda: {"ok": True})
    client = TestClient(app)

    assert client.post("/mutate").status_code == 401
    assert client.post("/mutate", headers={"X-MarketMind-API-Token": "wrong"}).status_code == 401
    assert client.post("/mutate", headers={"X-MarketMind-API-Token": "fixture-api-token"}).status_code == 200
    assert client.get("/read").status_code == 200


def test_required_local_api_token_fails_closed_when_missing(monkeypatch):
    from fastapi import FastAPI
    from market_observability.web_guard import install_cross_site_guard

    monkeypatch.delenv("MARKETMIND_API_TOKEN", raising=False)
    monkeypatch.setenv("MARKETMIND_API_TOKEN_REQUIRED", "1")
    app = FastAPI()
    install_cross_site_guard(app, require_api_token=True)
    app.post("/mutate")(lambda: {"ok": True})

    assert TestClient(app).post("/mutate").status_code == 503


def test_orchestrator_refuses_cross_site_posts(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(api, "load_settings", lambda: make_settings(tmp_path / "o.sqlite3", insight=False))
    with TestClient(api.create_app()) as client:
        evil = client.post("/api/orchestrator/refresh", headers={"Origin": "https://evil.example"})
        form = client.post("/api/orchestrator/ban-list", data={"symbols": "X"}, headers={"Sec-Fetch-Site": "cross-site"})
        read = client.get("/health", headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403 and form.status_code == 403 and read.status_code == 200


def test_health_lists_required_optional_deferred_and_version(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(api, "load_settings", lambda: make_settings(tmp_path / "o.sqlite3", insight=False))
    with TestClient(api.create_app()) as client:
        health = client.get("/health").json()
        version = client.get("/version").json()
    assert health["required"] == ["orchestrator", "athena", "tracker"]
    assert health["deferred"] == ["notifier", "telegram"]
    all_required_up = all(health[name] == "healthy" for name in health["required"])
    # T-212: an expired Kite session also degrades the platform. The test machine's real session decides that part,
    # so the expectation follows the same rule instead of assuming a logged-in machine (it failed every morning).
    kite_expired = health.get("zerodha") == "expired"
    assert health["platform"] == ("healthy" if all_required_up and not kite_expired else "degraded")
    assert version["service"] == "orchestrator" and version["commit"]
