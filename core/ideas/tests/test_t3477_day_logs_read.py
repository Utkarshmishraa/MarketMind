"""T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): System > Logs >
Whole day reads the watchdog's copy of every container's docker log, one hour part of one service a bounded page at a
time, redacted. Temp folders only, a fixed clock; no services, no network, no Kite."""
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import operations_logs as logs

NOW = datetime(2026, 11, 13, 17, 30, tzinfo=timezone.utc)   # 23:00 IST


def _part(root, day, service, hour, lines):
    folder = root / day / service
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{hour}.log").write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    _part(tmp_path, "2026-11-13", "ideas", "21", ["21:00:00.000 INFO  early"])
    _part(tmp_path, "2026-11-13", "ideas", "22", [f"22:{i // 60:02d}:{i % 60:02d}.000 INFO  line {i}" for i in range(1200)])
    _part(tmp_path, "2026-11-13", "jobs", "22", ["22:40:00.000 193/224 SRF: 51 trades",
                                                "22:41:00.000 WARN  login access_token=abcdefghijklmnop1234"])
    _part(tmp_path, "2026-11-12", "web", "10", ["10:00:00.000 ready"])
    (tmp_path / "notes").mkdir()
    return tmp_path


def test_defaults_are_the_newest_day_its_first_service_and_newest_hour(root):
    body = logs.day_read(root, now=NOW)
    assert body["days"] == ["2026-11-13", "2026-11-12"] and body["day"] == "2026-11-13"
    assert body["services"] == ["ideas", "jobs"] and body["service"] == "ideas"
    assert [h["hour"] for h in body["hours"]] == ["21", "22"] and body["hour"] == "22"
    assert len(body["lines"]) == logs.DAY_LINES_DEFAULT and body["lines"][-1].endswith("line 1199")   # newest last
    assert body["lines"][0].endswith("line 700") and body["before"]


def test_older_pages_follow_until_the_hours_first_line(root):
    first = logs.day_read(root, service="ideas", hour="22", limit=1000, now=NOW)
    second = logs.day_read(root, service="ideas", hour="22", limit=1000, before=first["before"], now=NOW)
    assert second["lines"][0].endswith("line 0") and second["lines"][-1].endswith("line 199")
    assert second["before"] is None   # nothing older in this hour
    assert len(set(first["lines"]) | set(second["lines"])) == 1200   # every line once, none twice


def test_a_page_never_reads_past_its_bounds(root, monkeypatch):
    monkeypatch.setattr(logs, "_CHUNK", 64)   # tiny chunks: the line cut between chunks is joined, never lost
    body = logs.day_read(root, service="ideas", hour="22", limit=5000, now=NOW)
    assert len(body["lines"]) == 1200 and body["lines"][0].endswith("line 0")
    assert logs.day_read(root, service="ideas", hour="22", limit=99999, now=NOW)["limit"] == logs.DAY_LINES_MAX


def test_search_and_redaction(root):
    body = logs.day_read(root, service="jobs", q="SRF", now=NOW)
    assert body["lines"] == ["22:40:00.000 193/224 SRF: 51 trades"]
    token = logs.day_read(root, service="jobs", now=NOW)["lines"][1]
    assert "abcdefghijklmnop1234" not in token


def test_bad_names_are_refused_and_a_missing_folder_is_said(root, tmp_path):
    for kw in ({"day": "../etc"}, {"service": "../../x"}, {"hour": "2a"}):
        with pytest.raises(ValueError):
            logs.day_read(root, now=NOW, **kw)
    assert logs.day_read(tmp_path / "none", now=NOW)["available"] is False
    assert logs.day_read(root, day="2026-11-01", now=NOW)["lines"] == []


def test_the_route_answers_and_refuses_bad_input(root, tmp_path, monkeypatch):
    from ideas.operations import Operations
    from ideas.storage import Repository

    monkeypatch.setenv("MARKETMIND_DAY_LOGS_DIR", str(root))
    app = FastAPI()
    app.include_router(Operations(Repository(tmp_path / "orchestrator.sqlite3"), {}).router())
    with TestClient(app) as client:
        body = client.get("/api/ideas/operations/logs/day", params={"service": "jobs"}).json()
        assert body["service"] == "jobs" and len(body["lines"]) == 2
        assert client.get("/api/ideas/operations/logs/day", params={"day": "13-11-2026"}).status_code == 422
        assert client.get("/api/ideas/operations/logs/day", params={"limit": 0}).status_code == 422
