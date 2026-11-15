"""T-3353 (owner 12 Nov 2026: "E: drive must hold a backup at all times"): the watchdog's attach check of the external backup
drive. It checks the drive root of data-volumes.json after_close.external_copy every run and writes ``external_drive`` into
storage.json; ``missing_since`` stays from the first run that missed it (one alert per outage) and clears when it is back.
Old code: storage.json had no external_drive and nothing checked the drive. A fake drive check, a fixed clock."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("t3353_watchdog", ROOT / "deploy" / "docker" / "watchdog.py")
wd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wd)
ss_spec = importlib.util.spec_from_file_location("t3353_survey", ROOT / "core" / "data_backup" / "storage_survey.py")
ss = importlib.util.module_from_spec(ss_spec)
ss_spec.loader.exec_module(ss)

NOW = datetime(2026, 11, 14, 17, 0, tzinfo=timezone.utc)   # 22:30 IST, SIMULATED
TARGET = "E:\\MarketMind-Backups"


def test_the_drive_root_is_checked_and_missing_since_holds_for_the_outage():
    seen = []
    def gone(path):
        seen.append(path)
        return False
    first = wd.external_drive_state(TARGET, None, NOW, exists=gone)
    assert seen == ["E:\\"]   # the drive root, never the folder (a fresh drive has none yet)
    assert first == {"target": TARGET, "drive": "E:", "attached": False, "missing_since": NOW.isoformat(),
                     "checked_at": NOW.isoformat()}
    later = wd.external_drive_state(TARGET, first, NOW + timedelta(minutes=5), exists=lambda p: False)
    assert later["missing_since"] == NOW.isoformat() and later["checked_at"] == (NOW + timedelta(minutes=5)).isoformat()
    back = wd.external_drive_state(TARGET, later, NOW + timedelta(minutes=9), exists=lambda p: True)
    assert back["attached"] is True and back["missing_since"] is None
    again = wd.external_drive_state(TARGET, back, NOW + timedelta(hours=1), exists=lambda p: False)
    assert again["missing_since"] == (NOW + timedelta(hours=1)).isoformat()   # a new outage: a new alert
    assert wd.external_drive_state(None, None, NOW) is None


def test_storage_step_writes_external_drive_from_the_volumes_file(tmp_path):
    data_root = tmp_path / "local-data" / "docker"
    volumes = tmp_path / "data-volumes.json"
    volumes.write_text(json.dumps({"volumes": [], "after_close": {"keep_days": 1, "external_copy": TARGET}}), encoding="utf-8")
    wd.storage_step(data_root, wd.POLICY.load_conf(), NOW, dry_run=False, allow_survey=False, survey_mod=ss,
                    volumes_file=volumes, drive_exists=lambda p: False)
    body = json.loads((data_root / "watchdog" / "storage.json").read_text(encoding="utf-8"))
    assert body["external_drive"]["attached"] is False and body["external_drive"]["drive"] == "E:"
    wd.storage_step(data_root, wd.POLICY.load_conf(), NOW + timedelta(minutes=1), dry_run=False, allow_survey=False,
                    survey_mod=ss, volumes_file=volumes, drive_exists=lambda p: False)
    body = json.loads((data_root / "watchdog" / "storage.json").read_text(encoding="utf-8"))
    assert body["external_drive"]["missing_since"] == NOW.isoformat()


def test_the_live_volumes_file_names_the_external_drive():
    body = json.loads((ROOT / "deploy" / "docker" / "data-volumes.json").read_text(encoding="utf-8"))
    assert body["after_close"]["external_copy"].startswith("E:")
