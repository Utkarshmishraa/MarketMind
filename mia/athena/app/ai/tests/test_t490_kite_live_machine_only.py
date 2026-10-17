"""T-490: a development PC (or a machine whose role is unknown) can never save Kite credentials, open the Kite login
or exchange a request token (CLAUDE.md "No Kite on the dev machine"). Fixture values only; no Kite call is made."""
import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from src.controllers import broker_controller  # noqa: E402
from src.services import kite_auth_service as kas  # noqa: E402
from src.services import machine_role as mr  # noqa: E402

FAKE_KEY = "fixturekey123456"
FAKE_SECRET = "fixturesecret987654321"
GATED = [
    ("post", "/broker/kite/credentials", {"api_key": FAKE_KEY, "api_secret": FAKE_SECRET}),
    ("get", "/broker/kite/login", None),
    ("post", "/broker/kite/connect", {"api_key": FAKE_KEY, "api_secret": FAKE_SECRET, "request_token": "rt-fixture"}),
    ("post", "/broker/kite/complete", {"request_token": "rt-fixture"}),
]


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    env_local = tmp_path / ".env.local"
    env_local.write_text(f"ZERODHA_API_KEY={FAKE_KEY}\nZERODHA_API_SECRET={FAKE_SECRET}\n", encoding="utf-8")
    monkeypatch.setattr(kas, "_ENV_LOCAL", env_local)
    for name in ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_API_SECRET",
                 "KITE_ACCESS_TOKEN", "MARKETMIND_ROLE"):
        monkeypatch.delenv(name, raising=False)
    # Hermetic role: no /etc/mia/mia.conf and no live-machines list from the machine running the tests.
    monkeypatch.setattr(mr, "MIA_CONF", tmp_path / "no-mia.conf")
    monkeypatch.setattr(mr, "LIVE_MACHINES", tmp_path / "no-live-machines.txt")
    calls = []

    def no_exchange(*args, **kwargs):
        calls.append(args)
        raise AssertionError("the token exchange must not run")

    monkeypatch.setattr(kas, "exchange_request_token", no_exchange)
    monkeypatch.setattr(kas, "verify_token", lambda: False)
    monkeypatch.setattr(broker_controller, "_facade", lambda: SimpleNamespace(kite_auth_service=kas))
    app = FastAPI()
    app.include_router(broker_controller.router)
    return TestClient(app), env_local, calls


def _call(http, method, path, body):
    if method == "get":
        return http.get(path, follow_redirects=False)
    return http.post(path, json=body)


@pytest.mark.parametrize("method,path,body", GATED)
@pytest.mark.parametrize("role", ["dev", None])
def test_dev_or_unknown_machine_is_refused_with_a_plain_reason(app_client, monkeypatch, method, path, body, role):
    http, env_local, calls = app_client
    if role:
        monkeypatch.setenv("MARKETMIND_ROLE", role)
    before = env_local.read_text(encoding="utf-8")
    resp = _call(http, method, path, body)
    assert resp.status_code == 403
    detail = resp.json()["detail"]
    assert detail.startswith("Kite login is blocked on this machine")
    assert ("development PC" in detail) and ("live machine" in detail)
    assert FAKE_KEY not in resp.text and FAKE_SECRET not in resp.text and "location" not in resp.headers
    assert calls == [] and env_local.read_text(encoding="utf-8") == before   # nothing saved, nothing exchanged


def test_live_machine_still_logs_in(app_client, monkeypatch):
    http, _env_local, _calls = app_client
    monkeypatch.setenv("MARKETMIND_ROLE", "live")
    resp = http.get("/broker/kite/login", follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["location"].startswith("https://kite.zerodha.com/connect/login?")
    assert http.post("/broker/kite/credentials", json={"api_key": FAKE_KEY, "api_secret": FAKE_SECRET}).status_code == 200


def test_status_and_disconnect_stay_available_on_a_dev_machine(app_client, monkeypatch):
    http, _env_local, _calls = app_client
    monkeypatch.setenv("MARKETMIND_ROLE", "dev")
    assert http.get("/broker/kite/status").status_code == 200
    assert http.post("/broker/kite/disconnect").json() == {"disconnected": True}


def test_role_order_matches_mm_policy(tmp_path):
    conf = tmp_path / "mia.conf"
    listed = tmp_path / "live-machines.txt"
    listed.write_text("# comment\nLIVE-PC\n", encoding="utf-8")
    assert mr.machine_role(env={"MARKETMIND_ROLE": "LIVE"}, mia_conf=conf, live_machines=listed, hostname="x")[0] == "live"
    conf.write_text("OTHER=1\nMIA_ROLE=dev\n", encoding="utf-8")
    assert mr.machine_role(env={}, mia_conf=conf, live_machines=listed, hostname="live-pc")[0] == "dev"   # conf beats host
    assert mr.machine_role(env={"MARKETMIND_ROLE": "live"}, mia_conf=conf, live_machines=listed)[0] == "live"   # env first
    conf.unlink()
    assert mr.machine_role(env={}, mia_conf=conf, live_machines=listed, hostname="live-pc")[0] == "live"
    assert mr.machine_role(env={}, mia_conf=conf, live_machines=listed, hostname="other")[0] is None
    assert mr.machine_role(env={"MARKETMIND_ROLE": "staging"}, mia_conf=conf, live_machines=listed, hostname="")[0] is None
