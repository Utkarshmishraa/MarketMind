"""T-3353 (owner 12 Nov 2026: "E: drive must hold a backup at all times"): the external backup drive not attached is ONE
BACKUP_DRIVE_MISSING alert per outage (data tier: ACTION whatever you hold), resolved when the drive is back, listed in the
feed with its ``drive`` block, and System > Storage says it in plain words. Old code: no kind, no producer, and the
storage page read "Copied" while the drive was gone. SIMULATED watchdog bodies, a fixed clock."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ideas import alert_budget
from ideas import storage_view as sv
from ideas.alerts import backup_drive, feed, ops_facts, service
from ideas.alerts.kinds import spec_kind_of
from ideas.ideas.store import IdeaStore
from shared.contracts import alert_types

T0 = datetime(2026, 11, 14, 17, 0, tzinfo=timezone.utc)   # 22:30 IST
GONE = {"target": "E:\\MarketMind-Backups", "drive": "E:", "attached": False, "missing_since": "2026-11-14T16:50:00+00:00",
        "checked_at": T0.isoformat()}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _open(conn, now):
    return [a for a in service.read(conn, open_only=True, now=now) if a["producer"] == backup_drive.PRODUCER]


def test_the_kind_is_in_the_data_tier_and_the_spec():
    assert "BACKUP_DRIVE_MISSING" in alert_types.data_alert_types()
    assert spec_kind_of("BACKUP_DRIVE_MISSING") == "backup_drive"
    row = {"event_type": "BACKUP_DRIVE_MISSING", "category": "DATA", "status": "ALERT_ONLY", "event_at": T0.isoformat()}
    assert alert_budget.tier_of(row, alert_budget.load_config()) == "action"


def test_one_alert_per_outage_resolved_when_the_drive_is_back(store):
    with store.connect() as conn:
        assert backup_drive.report_drive_in(conn, GONE, T0)["fired"] == 1
        later = {**GONE, "checked_at": (T0 + timedelta(minutes=5)).isoformat()}
        assert backup_drive.report_drive_in(conn, later, T0 + timedelta(minutes=5))["fired"] == 0
        (alert,) = _open(conn, T0 + timedelta(minutes=5))
        assert alert["kind"] == "BACKUP_DRIVE_MISSING" and alert["severity"] == "action" and alert["category"] == "DATA"
        assert alert["title"] == "Backup drive E: is not attached since 22:20: no backup copy can reach it until you plug it in"
        (row,) = [r for r in feed.service_only(conn, T0 + timedelta(minutes=5)) if r["event_type"] == "BACKUP_DRIVE_MISSING"]
        assert row["drive"]["drive"] == "E:" and "service" not in row and "capture" not in row
        back = {**GONE, "attached": True, "missing_since": None, "checked_at": (T0 + timedelta(minutes=9)).isoformat()}
        assert backup_drive.report_drive_in(conn, back, T0 + timedelta(minutes=9))["resolved"] == 1
        assert _open(conn, T0 + timedelta(minutes=10)) == []
        # a later outage is a new alert
        again = {**GONE, "missing_since": (T0 + timedelta(hours=1)).isoformat(), "checked_at": (T0 + timedelta(hours=1)).isoformat()}
        assert backup_drive.report_drive_in(conn, again, T0 + timedelta(hours=1))["fired"] == 1


def test_a_stale_or_missing_check_changes_nothing(store):
    with store.connect() as conn:
        assert "skipped" in backup_drive.report_drive_in(conn, None, T0)
        assert "skipped" in backup_drive.report_drive_in(conn, GONE, T0 + timedelta(hours=1))
        assert _open(conn, T0) == []


def test_the_monitor_pass_reads_it_from_the_watchdog_folder(store, tmp_path):
    (tmp_path / "storage.json").write_text(json.dumps({"external_drive": GONE}), encoding="utf-8")
    out = ops_facts.report_from_watchdog(store, T0, state_dir=tmp_path)
    assert out["drive"]["fired"] == 1


def test_system_storage_says_the_drive_is_missing_in_plain_words():
    body = {"written_at": T0.isoformat(), "survey": {}, "backup_disk": None, "policy": {},
            "backups": {"external": {"state": "ok", "at": "2026-11-13T23:21:50Z", "detail": "copied"}}, "external_drive": GONE}
    view = sv.build_view(body, T0)
    (row,) = [r for r in view["backups"] if r["id"] == "external"]
    assert row["level"] == "act" and row["word"] == "Drive missing"
    assert row["why"] == "E: is not attached (since 14 Nov 22:20): no copy can reach it; plug it in"
    assert view["headline"].startswith("Act now:") and "E: is not attached" in view["headline"]
    attached = sv.build_view({**body, "external_drive": {**GONE, "attached": True, "missing_since": None}}, T0)
    assert [r for r in attached["backups"] if r["id"] == "external"][0]["word"] == "Copied"
