"""T-3501 (review 13 Nov 2026): System > Storage dates the ideas store from the live ideas, not the dead decisions table.

Old code: core/config/storage_stores.json dated "Decisions, ideas and alerts" from decisions.created_at. Nothing has
written the decisions table since the NIFTY engine was retired (T-2144, 30 Oct), so the store's newest day stood still
while ideas were saved every session. The real catalogue entry is surveyed over a fixture orchestrator database built
with the real schemas (ideas.storage.Repository, ideas.ideas.store.IdeaStore): ideas of today and an empty decisions
table -> the newest day is today. Fixed clock; SIMULATED rows."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ss = _load("t3501_survey", ROOT / "core" / "data_backup" / "storage_survey.py")
NOW = datetime(2026, 11, 13, 10, 30, tzinfo=timezone.utc)   # 16:00 IST, Friday 13 Nov 2026
TODAY = "2026-11-13"


def _ideas_store() -> dict:
    catalogue = json.loads((ROOT / "core" / "config" / "storage_stores.json").read_text(encoding="utf-8"))
    return next(s for s in catalogue["stores"] if s["id"] == "decisions")


def _orchestrator_db(root: Path, sessions: list[str]) -> Path:
    from ideas.ideas.store import IdeaStore
    from ideas.storage import Repository
    folder = root / _ideas_store()["volume"]
    folder.mkdir(parents=True)
    db = folder / "orchestrator.sqlite3"
    Repository(db).initialize()          # the decisions table exists and is empty, as live since 30 Oct
    IdeaStore(db, "LIVE").initialize()   # the ideas tables
    conn = sqlite3.connect(db)
    conn.executemany("INSERT INTO ideas (idea_id, mode, kind, symbol, opened_session, payload_json) "
                     "VALUES (?, 'LIVE', 'OPTION', 'NIFTY', ?, '{}')",
                     [(f"SIM-{n}", day) for n, day in enumerate(sessions)])
    conn.commit()
    conn.close()
    return db


def test_the_ideas_store_is_dated_from_its_ideas_when_decisions_is_empty(tmp_path):
    db = _orchestrator_db(tmp_path, ["2026-11-02", "2026-11-12", TODAY])
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM decisions").fetchone() == (0,)
    row = ss.survey(tmp_path, {"stores": [_ideas_store()]}, None, now=NOW)["stores"][0]
    assert (row["state"], row["first_day"], row["last_day"]) == ("ok", "2026-11-02", TODAY)


def test_the_catalogue_no_longer_reads_the_decisions_table():
    assert _ideas_store()["dates"]["table"] != "decisions"
