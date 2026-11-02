"""T-1190: the shared service-token guard fails closed and never leaks the token."""
from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from shared.observability import service_token as st


def guarded_app():
    app = FastAPI()
    st.install_service_token_guard(app, "unit")

    @app.post("/w")
    def write():
        return {"ok": True}

    @app.get("/r")
    def read():
        return {"ok": True}
    return app


@pytest.fixture
def token_file(tmp_path, monkeypatch):
    path = tmp_path / "service-token"
    path.write_text("s3cret-value\n", encoding="utf-8")
    monkeypatch.setenv(st.ENV, str(path))
    return path


def anonymous(app):
    client = TestClient(app)
    client.headers.pop(st.HEADER, None)
    return client


def test_writes_need_the_token_and_reads_do_not(token_file):
    client = anonymous(guarded_app())
    assert client.get("/r").status_code == 200
    refused = client.post("/w")
    assert refused.status_code == 401 and refused.json() == {"detail": "service token required"}
    assert client.post("/w", headers={st.HEADER: "s3cret-valuX"}).status_code == 401
    assert client.post("/w", headers={st.HEADER: "s3cret-value"}).json() == {"ok": True}
    for method in ("PUT", "PATCH", "DELETE"):
        assert client.request(method, "/w").status_code == 401


@pytest.mark.parametrize("setup", ["unset", "missing", "empty"])
def test_fails_closed_when_the_token_is_not_configured(setup, tmp_path, monkeypatch, caplog):
    path = tmp_path / "service-token"
    if setup == "unset":
        monkeypatch.delenv(st.ENV, raising=False)
    else:
        monkeypatch.setenv(st.ENV, str(path))
        if setup == "empty":
            path.write_text("  \n", encoding="utf-8")
    st._warned.discard(f"unit-{setup}")
    app = FastAPI()
    st.install_service_token_guard(app, f"unit-{setup}")
    app.post("/w")(lambda: {"ok": True})
    client = anonymous(app)
    with caplog.at_level(logging.WARNING, logger=st.__name__):
        assert client.post("/w", headers={st.HEADER: ""}).status_code == 401
        assert client.post("/w", headers={st.HEADER: "anything"}).status_code == 401
    assert sum("service_token_unconfigured" in r.getMessage() for r in caplog.records) == 1   # logged once
    assert st.service_headers() == {}


def test_token_written_after_start_is_picked_up_and_never_logged(tmp_path, monkeypatch, caplog):
    path = tmp_path / "service-token"
    monkeypatch.setenv(st.ENV, str(path))
    client = anonymous(guarded_app())
    with caplog.at_level(logging.DEBUG):
        assert client.post("/w", headers={st.HEADER: "late-token"}).status_code == 401
        path.write_text("late-token", encoding="utf-8")
        assert client.post("/w", headers={st.HEADER: "late-token"}).status_code == 200
    assert st.service_headers() == {st.HEADER: "late-token"}
    assert not any("late-token" in r.getMessage() for r in caplog.records)


def test_telemetry_posts_carry_the_token(token_file, monkeypatch):
    """The Operations collector (decisions /api/ideas/operations/events) is a write route: every service's telemetry
    client must attach the token or all central logs would be refused."""
    import threading
    from shared.observability import client as telemetry
    sent, done = [], threading.Event()

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n):
            return b""

    def fake_urlopen(request, timeout):
        sent.append({k.lower(): v for k, v in request.header_items()})
        done.set()
        return Reply()
    monkeypatch.setattr(telemetry, "urlopen", fake_urlopen)
    client = telemetry.TelemetryClient("unit")
    client.emit("unit_event")
    assert done.wait(5)
    client.close()
    assert sent[0][st.HEADER.lower()] == "s3cret-value"
