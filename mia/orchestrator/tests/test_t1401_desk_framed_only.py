"""T-1401 (owner 23 Oct 2026: "no standalone application opening"): the Desk runs only inside the web app's shell. A
browser's top-level visit to this service's Desk page (Sec-Fetch-Dest: document) is redirected to the web app's Desk
page; the web page's frame (Sec-Fetch-Dest: iframe) and non-browser reads still get the page. The API stays."""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.tests.test_runtime import make_settings


def _client(directory: str) -> TestClient:
    return TestClient(create_app(make_settings(Path(directory) / "api.sqlite3", insight=False)))


def test_top_level_visit_redirects_to_the_web_desk(monkeypatch):
    monkeypatch.delenv("MARKETMIND_WEB_URL", raising=False)
    monkeypatch.delenv("MARKETMIND_WEB_PORT", raising=False)
    with tempfile.TemporaryDirectory() as directory, _client(directory) as client:
        for path in ("/", "/dashboard"):
            r = client.get(path, headers={"Sec-Fetch-Dest": "document"}, follow_redirects=False)
            assert r.status_code == 302, path
            assert r.headers["location"] == "http://testserver:4000/orchestrator", path   # T-1603: the live port
        # behind the web app's proxy (/orchestrator-ui): the same origin's Desk page
        r = client.get("/", headers={"Sec-Fetch-Dest": "document", "X-Forwarded-Host": "127.0.0.1:4000"}, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "/orchestrator"
        monkeypatch.setenv("MARKETMIND_WEB_PORT", "3000")   # the local copy's stack (compose passes its published port)
        r = client.get("/", headers={"Sec-Fetch-Dest": "document"}, follow_redirects=False)
        assert r.headers["location"] == "http://testserver:3000/orchestrator"
        monkeypatch.setenv("MARKETMIND_WEB_URL", "http://127.0.0.1:3000/")
        r = client.get("/", headers={"Sec-Fetch-Dest": "document"}, follow_redirects=False)
        assert r.headers["location"] == "http://127.0.0.1:3000/orchestrator"


def test_the_frame_and_api_still_answer():
    with tempfile.TemporaryDirectory() as directory, _client(directory) as client:
        framed = client.get("/", headers={"Sec-Fetch-Dest": "iframe"})
        assert framed.status_code == 200 and "desk-v2.js" in framed.text
        plain = client.get("/")   # a non-browser read (smoke checks, curl): the page, no redirect
        assert plain.status_code == 200 and "desk-v2.js" in plain.text
        assert client.get("/api/orchestrator/status", headers={"Sec-Fetch-Dest": "document"}).status_code == 200
