"""T-488 (live check 24 Oct on 387f5b60): the live TEST store replay.sqlite3 was at user_version 3 while the numbered
migrations are at 5 (orchestrator.sqlite3 5/5, tracker 2/2). Root cause: the TEST-store callers each built their own
IdeaStore(..., "REPLAY") and only initialised (= migrated) it when TEST mode was used, and nothing migrated it on a
deploy. Now test_mode.open_store() is the one opener (schema + migrations) and decisions migrates an existing TEST store
at every start."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from market_observability.sqlite_migrations import migrate
from orchestrator import test_mode
from orchestrator.ideas.persistence_migrations import _MIGRATIONS

MIA = Path(__file__).resolve().parents[2]
LATEST = len(_MIGRATIONS)


def _settings(tmp_path: Path) -> Path:
    path = tmp_path / "settings.yaml"
    path.write_text("test_mode:\n  enabled: true\n  database: data/replay.sqlite3\n", encoding="utf-8")
    return path


def _old_store(db: Path, version: int = 3) -> None:
    db.parent.mkdir(parents=True, exist_ok=True)
    migrate(db, _MIGRATIONS[:version])


def _version(db: Path) -> int:
    with sqlite3.connect(db) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def test_an_existing_test_store_at_version_3_is_migrated_to_the_latest(tmp_path):
    settings = _settings(tmp_path)
    db = tmp_path / "data" / "replay.sqlite3"
    _old_store(db)
    assert _version(db) == 3 and LATEST >= 5
    result = test_mode.migrate_store(settings)
    assert result.applied == list(range(4, LATEST + 1)) and _version(db) == LATEST
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='idea_card_verdicts'").fetchone()
    assert test_mode.migrate_store(settings).applied == []          # idempotent


def test_a_missing_test_store_is_not_created_at_start(tmp_path):
    settings = _settings(tmp_path)
    assert test_mode.migrate_store(settings) is None
    assert not (tmp_path / "data" / "replay.sqlite3").exists()


def test_open_store_migrates_the_file_it_opens(tmp_path):
    db = tmp_path / "replay.sqlite3"
    _old_store(db)
    store = test_mode.open_store(db)
    assert store.mode == "REPLAY" and _version(db) == LATEST


def test_every_test_store_opener_goes_through_open_store_and_decisions_migrates_at_start():
    for rel in ("orchestrator/ideas/router.py", "orchestrator/desk_ai_router.py", "replay_lab/replay_ideas.py",
                "replay_lab/staged_replay.py"):
        text = (MIA / rel).read_text(encoding="utf-8")
        assert 'IdeaStore(Path(gate["database"])' not in text and "open_store" in text, rel
    api = (MIA / "orchestrator" / "api.py").read_text(encoding="utf-8")
    lifespan = api[api.index("async def lifespan"):]
    assert lifespan.index("idea_store.initialize()") < lifespan.index("test_mode.migrate_store()") < lifespan.index("engine.create_decision()")
