"""T-795 (owner 15 Oct): AIAD in a Docker container on the private compose network. Every switch is opt-in and the
defaults stay loopback-only; the browser-session routes never accept the service name."""
import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.cli import main as cli
from aiad.providers import ollama_discovery as od
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate
from tests.test_service_api import BODY, fake_result


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "svc.sqlite3"
    c = connect(path)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    monkeypatch.setattr(api_app, "run_intelligence", fake_result)
    return path, token


def _post(app, host, token):
    client = TestClient(app, base_url=f"http://{host}:8766")
    return client.post("/v1/intelligence/jobs", json=BODY, headers={"Authorization": f"Bearer {token}"})


def test_service_routes_accept_the_one_configured_service_name(db, monkeypatch):
    path, token = db
    monkeypatch.setenv("AIAD_SERVICE_HOST", "aiad")
    app = create_app("ui-session-token", db_path=path)
    assert _post(app, "aiad", token).status_code == 202
    assert _post(app, "aiad-evil", token).status_code == 403
    assert _post(app, "evil.example", token).status_code == 403
    ui = TestClient(app, base_url="http://aiad:8766")
    assert ui.get("/v1/health", headers={"X-AIAD-Token": "ui-session-token"}).status_code == 403   # browser routes: loopback only


@pytest.mark.parametrize("value", ["", "Bad Name", "a.b", "localhost", "aiad;rm", "-x"])
def test_without_a_valid_service_name_only_loopback_is_accepted(db, monkeypatch, value):
    path, token = db
    monkeypatch.setenv("AIAD_SERVICE_HOST", value)
    app = create_app("ui-session-token", db_path=path)
    assert _post(app, "aiad", token).status_code == 403
    assert _post(app, "127.0.0.1", token).status_code == 202


def _health(app, host, token="ui-session-token"):
    headers = {"X-AIAD-Token": token} if token else {}
    return TestClient(app, base_url=f"http://{host}:8766").get("/v1/health", headers=headers).status_code


def test_session_routes_accept_the_service_name_only_when_the_page_switch_is_set(db, monkeypatch):
    # T-1015 (owner 18 Oct): the AI page container calls the session routes as http://aiad:8766
    path, _ = db
    monkeypatch.setenv("AIAD_SERVICE_HOST", "aiad")
    monkeypatch.setenv("AIAD_SESSION_SERVICE_HOST", "aiad")
    app = create_app("ui-session-token", db_path=path)
    assert _health(app, "aiad") == 200
    assert _health(app, "aiad", token=None) == 401                 # the session token is still required
    assert _health(app, "aiad", token="wrong") == 401
    assert _health(app, "aiad-evil") == 403 and _health(app, "evil.example") == 403
    assert _health(app, "127.0.0.1") == 200


@pytest.mark.parametrize("value", ["", "Bad Name", "a.b", "localhost", "aiad;rm", "-x"])
def test_without_a_valid_page_switch_session_routes_stay_loopback_only(db, monkeypatch, value):
    path, _ = db
    monkeypatch.setenv("AIAD_SERVICE_HOST", "aiad")                # the MIA service switch alone never opens them
    monkeypatch.setenv("AIAD_SESSION_SERVICE_HOST", value)
    app = create_app("ui-session-token", db_path=path)
    assert _health(app, "aiad") == 403
    assert _health(app, "127.0.0.1") == 200


@pytest.mark.parametrize("bind,service,expected", [
    ("", "", "127.0.0.1"), ("0.0.0.0", "", "127.0.0.1"), ("0.0.0.0", "aiad", "0.0.0.0"),
    ("10.0.0.5", "aiad", "127.0.0.1"), ("127.0.0.1", "aiad", "127.0.0.1")])
def test_serve_binds_all_interfaces_only_with_a_service_name(monkeypatch, bind, service, expected):
    monkeypatch.setenv("AIAD_BIND_HOST", bind)
    monkeypatch.setenv("AIAD_SERVICE_HOST", service)
    assert cli.serve_bind_host() == expected


@pytest.mark.parametrize("url,flag,expected", [
    ("", "", "http://127.0.0.1:11434"),
    ("http://host.docker.internal:11434", "1", "http://host.docker.internal:11434"),
    ("http://host.docker.internal:11434", "", "http://127.0.0.1:11434"),      # not declared: never trusted
    ("http://ollama.example:11434", "1", "http://127.0.0.1:11434"),           # a remote host never counts as local
    ("https://host.docker.internal:11434", "1", "http://127.0.0.1:11434"),
    ("http://127.0.0.1:11500", "", "http://127.0.0.1:11500")])
def test_ollama_endpoint_is_this_machine_only(monkeypatch, url, flag, expected):
    monkeypatch.setenv("AIAD_OLLAMA_URL", url)
    monkeypatch.setenv("AIAD_OLLAMA_DOCKER_HOST", flag)
    assert od.endpoint_from_env() == expected
    assert od.is_loopback(expected)


def test_the_docker_gateway_is_local_only_when_declared(monkeypatch):
    monkeypatch.delenv("AIAD_OLLAMA_DOCKER_HOST", raising=False)
    assert od.is_loopback("http://host.docker.internal:11434") is False
    monkeypatch.setenv("AIAD_OLLAMA_DOCKER_HOST", "1")
    assert od.is_loopback("http://host.docker.internal:11434") is True
    assert od.is_loopback("http://evil.docker.internal:11434") is False
