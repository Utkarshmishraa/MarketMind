"""R-101: append-only alert history (every tier, idempotent), display marks, CSV export, the per-user daily alert cap
(server-side, shared by every device) and the dashboard wiring. No Kite, no network, no orders."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.alert_acks import AlertAcks
from orchestrator.alert_history import AlertHistory, HistoryError
from orchestrator.alert_history_router import build_router
from orchestrator.storage import Repository

DASH = Path(__file__).resolve().parents[1] / "dashboard"
ROOT = Path(__file__).resolve().parents[3]
DAY = "2026-10-06"
ALERTS = [
    {"event_id": "e1", "event_at": "2026-10-06T04:00:00+00:00", "tier": "critical", "event_type": "STOP_HIT",
     "category": "PERSONAL_TRADE", "position_id": "p1", "name": "NIFTY 24500 CE", "summary": "Stop hit"},
    {"event_id": "e2", "event_at": "2026-10-06T04:05:00+00:00", "tier": "action", "event_type": "TARGET_1_HIT",
     "category": "PERSONAL_TRADE", "position_id": "p1", "idea_id": "i1"},
    {"event_id": "e3", "event_at": "2026-10-06T04:06:00+00:00", "tier": "info", "event_type": "IDEA_EXPIRED"},
    {"event_id": "old", "event_at": "2026-10-05T04:06:00+00:00", "tier": "info", "event_type": "IDEA_EXPIRED"},
]


@pytest.fixture
def repo(tmp_path):
    return Repository(tmp_path / "o.sqlite3")


@pytest.fixture
def hist(repo):
    clock = lambda: datetime(2026, 10, 6, 10, 0, tzinfo=timezone.utc)  # noqa: E731
    return AlertHistory(repo, source=lambda day: [a for a in ALERTS if a["event_at"].startswith(day)], clock=clock)


def test_every_tier_is_recorded_once_and_never_rewritten(hist, repo):
    body = hist.day(DAY)
    assert body["count"] == 3 and body["by_tier"] == {"critical": 1, "action": 1, "info": 1}
    hist.day(DAY)
    hist.ensure(); hist._ready = False; hist.ensure()          # idempotent migration
    assert hist.day(DAY)["count"] == 3
    assert hist.day("2026-10-05")["count"] == 1               # a past date can be mirrored later
    with sqlite3.connect(repo.database_path) as c:
        assert c.execute("SELECT COUNT(*) FROM alert_history").fetchone()[0] == 4
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_display_marks_and_acks_are_reported(hist, repo):
    hist.day(DAY)
    assert hist.mark([{"event_id": "e2", "state": "capped"}, {"event_id": "e3", "state": "COLLAPSED"}]) == 2
    assert hist.mark([{"event_id": "e2", "state": "CAPPED"}]) == 0          # the first fact is kept
    with pytest.raises(HistoryError):
        hist.mark([{"event_id": "e2", "state": "DELETED"}])
    AlertAcks(repo, critical_events={"STOP_HIT"}).ack("e1", kind="STOP_HIT")
    rows = {r["event_id"]: r for r in hist.day(DAY)["items"]}
    assert rows["e1"]["acked"] and rows["e2"]["capped"] and rows["e3"]["collapsed"] and not rows["e2"]["acked"]


def test_csv_export_has_every_alert(hist):
    text = hist.csv(DAY)
    lines = text.strip().splitlines()
    assert lines[0].startswith("event_id,session,event_at,tier") and len(lines) == 4
    assert lines[1].startswith("e1,") and ",critical," in lines[1]


def test_cap_is_server_side_and_validated(hist, tmp_path):
    assert hist.cap()["value"] is None and hist.cap()["choices"]
    assert hist.set_cap(10, "phone")["value"] == 10
    other = AlertHistory(hist.repo)                                         # another device reads the same value
    assert other.cap()["value"] == 10 and other.cap()["source"] == "phone"
    assert hist.set_cap(None)["value"] is None
    with pytest.raises(HistoryError):
        hist.set_cap(100000)
    assert "never capped" in hist.cap()["rule"]


def test_router(hist):
    app = FastAPI(); app.include_router(build_router(hist))
    client = TestClient(app)
    assert client.get(f"/api/orchestrator/alerts/history?date={DAY}").json()["count"] == 3
    assert client.get("/api/orchestrator/alerts/history?date=nope").status_code == 400
    r = client.get(f"/api/orchestrator/alerts/history.csv?date={DAY}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    assert client.post("/api/orchestrator/alerts/history/marks", json={"items": [{"event_id": "e1", "state": "SHOWN"}]}).json()["new"] == 1
    assert client.post("/api/orchestrator/ui-prefs/alert-cap", json={"value": 20}).json()["value"] == 20
    assert client.post("/api/orchestrator/ui-prefs/alert-cap", json={"value": 0}).json()["value"] is None
    assert client.post("/api/orchestrator/ui-prefs/alert-cap", json={"value": 999}).status_code == 400


def test_dashboard_wiring():
    html = (DASH / "index.html").read_text(encoding="utf-8")
    assert 'class="topbar-row topbar-row1"' in html and 'class="topbar-row topbar-row2"' in html
    assert "<h2>Markets" not in html and "<h2>NIFTY day replay" not in html          # no page titles under the header
    # served through the :3000 proxy's existing file list (alert-acks.js), so no new root file is needed
    js = (DASH / "alert-acks.js").read_text(encoding="utf-8")
    hist = js[js.index("R-101 alert history"):]
    assert "const BASE = '/api/orchestrator'" in hist and "'/alerts/history?date='" in hist and "'/alerts/history.csv?date='" in hist
    assert "'/ui-prefs/alert-cap'" in hist and "'/alerts/history/marks'" in hist
    assert "localStorage" not in hist
    view = (DASH / "ideas-view.js").read_text(encoding="utf-8") + (DASH / "alerts-panel.js").read_text(encoding="utf-8")
    assert "cap reached" in view and "'Ack'" not in view
    assert "Snooze ' + m + 'm'" not in js and "aria-haspopup" in js
    api = (ROOT / "mia" / "orchestrator" / "api.py").read_text(encoding="utf-8")
    assert "build_alert_history_router" in api
    for bad in ("place_order", "modify_order", "cancel_order"):
        assert bad not in js and bad not in (Path(__file__).resolve().parents[1] / "alert_history.py").read_text(encoding="utf-8")
