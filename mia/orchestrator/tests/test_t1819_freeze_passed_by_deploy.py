"""T-1819: the containers hold no deploy/ops.conf; the change-freeze rows read the window the deploy passes them
(MIA_FREEZE_START / MIA_FREEZE_END) and resolve it to today's clock times, instead of 'missing from file'."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from orchestrator import settings_overview as so

IST = timezone(timedelta(hours=5, minutes=30))
MIA = Path(__file__).resolve().parents[2]


def _entry(key: str) -> dict:
    return {"id": f"ops.{key.lower()}", "group": "ops", "label": key, "meaning": "m", "unit": "anchor", "range": "r",
            "risk_class": "SAFETY_LIMIT", "status": "NOT_APPLICABLE", "decided_by": "USER", "how_to_change": "ask",
            "default": "x", "source": {"kind": "conf", "file": "deploy/ops.conf", "key": key}}


def _rows(tmp_path: Path, environ: dict) -> dict:
    root = tmp_path / "container"          # a container checkout: mia/config, no deploy/ops.conf
    (root / "mia").mkdir(parents=True)
    files = so.Files(root, MIA / "config")
    registry = {"settings": [_entry("FREEZE_START"), _entry("FREEZE_END"), _entry("OTHER_KEY")]}
    rows = so.build_rows(registry, files, environ)
    so.resolve_anchors(rows, files, datetime(2026, 10, 29, 10, 0, tzinfo=IST))
    return {r["id"]: r for r in rows}


def test_freeze_rows_read_the_window_the_deploy_passes(tmp_path):
    by = _rows(tmp_path, {"MIA_FREEZE_START": "CM_CAS.open-60m", "MIA_FREEZE_END": "FO.close+5m"})
    assert by["ops.freeze_start"]["value"] == "CM_CAS.open-60m"
    assert by["ops.freeze_start"]["origin"] == "passed by the deploy"
    assert by["ops.freeze_end"]["value"] == "FO.close+5m"
    assert by["ops.freeze_start"]["resolved"]["fields"][""]["time"] == "08:15"
    assert by["ops.freeze_end"]["resolved"]["fields"][""]["time"] == "15:45"
    assert by["ops.other_key"]["origin"] == "missing from file"     # only the passed keys fall back


def test_nothing_passed_stays_missing(tmp_path):
    by = _rows(tmp_path, {})
    assert by["ops.freeze_start"]["value"] is None
    assert by["ops.freeze_start"]["origin"] == "missing from file"
