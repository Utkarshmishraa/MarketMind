"""T-1551 tick spool retention, the measuring half: the storage survey reads the spool owner's clean-up record
(spool/cleanup.json, written by the collector engine) read-only into the store row, says 'none' when it is missing,
and the real catalogue declares it for the tick spool with the engine's one setting."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ss = _load("t1551_survey", ROOT / "core" / "data_backup" / "storage_survey.py")
REAL = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))
SPOOL = next(s for s in REAL["stores"] if s["id"] == "tick-spool")


def _volume(tmp_path: Path, record: dict | None) -> Path:
    root = tmp_path / "v"
    spool = root / "replay-data" / "market_minds" / "spool"
    (spool / "2026-10-23").mkdir(parents=True)
    (spool / "2026-10-23" / "ticks-10.ndjson").write_bytes(b"t" * 10)
    if record is not None:
        (spool / "cleanup.json").write_text(json.dumps(record), encoding="utf-8")
    return root


def test_tick_spool_retention_catalogue_has_one_setting_and_a_clean_up_record():
    assert SPOOL["retention"]["config"] == "signal_engine.yaml" and SPOOL["retention"]["key"] == "data.spool_keep_days"
    assert SPOOL["cleanup"]["file"] == "market_minds/spool/cleanup.json" and SPOOL["cleanup"]["expected_hours"] == 36


def test_tick_spool_retention_survey_reads_the_last_clean_up(tmp_path):
    record = {"schema": "mm.spool_cleanup.v1", "at": "2026-10-23T10:40:00+00:00", "day": "2026-10-23", "keep_days": 3,
              "removed": ["2026-10-17", "2026-10-18"], "compacted_late": ["2026-10-17"], "kept_uncompacted": [],
              "failed": [], "ok": True}
    root = _volume(tmp_path, record)
    body = ss.survey(root, {"stores": [SPOOL]}, ROOT / "core" / "config", now=NOW)
    row = body["stores"][0]
    assert row["state"] == "ok" and row["first_day"] == row["last_day"] == "2026-10-23"   # the record is not a day
    assert row["cleanup"] == {"expected_hours": 36, "by": SPOOL["cleanup"]["by"], "state": "ok",
                              "at": "2026-10-23T10:40:00+00:00", "removed": 2, "compacted_late": 1,
                              "kept_uncompacted": [], "kept": [], "failed": []}   # T-3962 added "kept": the days kept on purpose


def test_tick_spool_retention_survey_says_none_without_a_record(tmp_path):
    root = _volume(tmp_path, None)
    row = ss.survey(root, {"stores": [SPOOL]}, ROOT / "core" / "config", now=NOW)["stores"][0]
    assert row["cleanup"]["state"] == "none" and row["cleanup"]["at"] is None
