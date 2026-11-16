"""T-1401 (owner 23 Oct 2026: "no standalone application opening"): the Desk runs only inside the web app's shell. A
browser's top-level visit to this service's Desk page (Sec-Fetch-Dest: document) is redirected to the web app's Desk
page. T-1645 (owner 24 Oct 2026): the old framed Desk page is deleted, so every visit (a frame or a non-browser read too)
is sent to the web app's React Desk. The API stays."""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.tests.test_runtime import make_settings


def _client(directory: str) -> TestClient:
    return TestClient(create_app(make_settings(Path(directory) / "api.sqlite3", insight=False)))


def test_top_level_visit_redirects_to_the_web_desk(monkeypatch):
    monkeypatch.delenv("MARKETMIND_WEB_URL", raising=False)
    monkeypatch.delenv("MARKETMIND_WEB_PORT", raising=False)
    with tempfile.TemporaryDirectory() as directory, _client(directory) as client:
        r = client.get("/", headers={"Sec-Fetch-Dest": "document"}, follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"] == "http://testserver:4000/ideas"   # T-1603: the live port
        # T-2838: the retired Dashboard name has no route left (old code: 302 to the Desk)
        assert client.get("/dashboard", follow_redirects=False).status_code == 404
        # behind the web app's proxy (/orchestrator-ui): the same origin's Desk page
        r = client.get("/", headers={"Sec-Fetch-Dest": "document", "X-Forwarded-Host": "127.0.0.1:4000"}, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "/ideas"
        monkeypatch.setenv("MARKETMIND_WEB_PORT", "3000")   # the local copy's stack (compose passes its published port)
        r = client.get("/", headers={"Sec-Fetch-Dest": "document"}, follow_redirects=False)
        assert r.headers["location"] == "http://testserver:3000/ideas"
        monkeypatch.setenv("MARKETMIND_WEB_URL", "http://127.0.0.1:3000/")
        r = client.get("/", headers={"Sec-Fetch-Dest": "document"}, follow_redirects=False)
        assert r.headers["location"] == "http://127.0.0.1:3000/ideas"


def test_every_visit_goes_to_the_web_desk_and_the_api_still_answers():
    with tempfile.TemporaryDirectory() as directory, _client(directory) as client:
        for headers in ({"Sec-Fetch-Dest": "iframe"}, {}):   # the old frame, a non-browser read (curl): no old page left
            r = client.get("/", headers=headers, follow_redirects=False)
            assert r.status_code == 302 and r.headers["location"].endswith("/ideas"), headers
        for path in ("/desk-v2.js", "/dashboard.css", "/index.html", "/ui-kpi.js", "/chart-library.js", "/coach-content.json"):
            assert client.get(path).status_code == 404, path   # the old Desk's files are not served any more
        assert client.get("/api/ideas/status", headers={"Sec-Fetch-Dest": "document"}).status_code == 200
