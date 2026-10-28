"""T-1640: the jobs batches write only the jobs-owned volume. The files they wrote into the decisions and market-data
volumes are copied there once (batch_scheduler.store_move): never deleting or changing a source, never overwriting a
target, verified before a rename, idempotent; the readers find the files at the new places by the same variables."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from batch_scheduler import store_move


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_digest(root: Path) -> dict:
    return {str(p.relative_to(root)): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def old_layout(tmp_path, monkeypatch):
    """The old places (decisions and market-data volumes) with files, and the jobs environment of compose.yaml."""
    orch, insight, jobs = tmp_path / "orchestrator", tmp_path / "insight", tmp_path / "jobs"
    orch.mkdir()
    db = orch / "orchestrator.sqlite3"
    sqlite3.connect(db).close()
    ledger = sqlite3.connect(orch / "orchestrator-paper-ledger.sqlite3")
    ledger.execute("PRAGMA journal_mode=WAL")
    ledger.execute("CREATE TABLE paper_ledger (session TEXT, idea_id TEXT)")
    ledger.executemany("INSERT INTO paper_ledger VALUES (?, ?)", [("2026-10-23", f"i{n}") for n in range(50)])
    ledger.commit()
    ledger.close()
    (orch / "batch_scheduler" / "results").mkdir(parents=True)
    (orch / "batch_scheduler" / "state.json").write_text('{"version": 1, "jobs": {"paper_ledger": {}}}', encoding="utf-8")
    (orch / "batch_scheduler" / "results" / "paper_ledger_2026-10-23.json").write_text("{}", encoding="utf-8")
    (orch / "budget_reports").mkdir()
    (orch / "budget_reports" / "budget-2026-10-23.json").write_text('{"verdict": "WITHIN"}', encoding="utf-8")
    events = tmp_path / "events"
    (events / "cache").mkdir(parents=True)
    (events / "nse_fo_ban.json").write_text('{"source": "nse_fo_ban", "events": []}', encoding="utf-8")
    (events / "cache" / "abc.body").write_bytes(b"x" * 1000)
    (insight / "archive" / "2026-10-23").mkdir(parents=True)
    (insight / "archive" / "2026-10-23" / "manifest.json").write_text('{"day": "2026-10-23"}', encoding="utf-8")
    config = tmp_path / "market_events.yaml"
    config.write_text(f"data_dir: {events.as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv("MARKET_EVENTS_CONFIG", str(config))
    env = {"ORCHESTRATOR_DB_PATH": str(db), "INSIGHT_DATA_CACHE": str(insight), "MIA_JOBS_STATE_DIR": str(jobs),
           "MIA_PAPER_LEDGER_DB": str(jobs / "orchestrator-paper-ledger.sqlite3"),
           "BATCH_SCHEDULER_STATE": str(jobs / "batch_scheduler" / "state.json"),
           "MARKET_EVENTS_DIR": str(jobs / "market_events"), "MIA_BUDGET_REPORT_DIR": str(jobs / "budget_reports"),
           "MIA_ARCHIVE_DIR": str(jobs / "archive")}
    return {"env": env, "orch": orch, "insight": insight, "events": events, "jobs": jobs, "root": tmp_path}


def _sources(layout) -> dict:
    return {name: _tree_digest(layout[name]) for name in ("orch", "insight", "events")}


def test_first_start_copies_every_old_file_verified_and_keeps_the_sources(old_layout):
    before = _sources(old_layout)
    body = store_move.run(old_layout["env"])
    assert body["state"] == "done", body
    assert set(body["moves"]) == {"paper-ledger", "batch-state", "budget-reports", "market-events", "archive"}
    assert all(m["status"] == "verified" for m in body["moves"].values()), body["moves"]
    jobs = old_layout["jobs"]
    rows = sqlite3.connect(jobs / "orchestrator-paper-ledger.sqlite3").execute("SELECT COUNT(*) FROM paper_ledger").fetchone()[0]
    assert rows == 50
    assert json.loads((jobs / "batch_scheduler" / "state.json").read_text())["jobs"] == {"paper_ledger": {}}
    assert (jobs / "batch_scheduler" / "results" / "paper_ledger_2026-10-23.json").is_file()
    assert (jobs / "market_events" / "cache" / "abc.body").read_bytes() == b"x" * 1000
    assert (jobs / "budget_reports" / "budget-2026-10-23.json").is_file()
    assert (jobs / "archive" / "2026-10-23" / "manifest.json").is_file()
    assert _sources(old_layout) == before   # never deleted or changed: the owner removes the old files
    marker = json.loads((jobs / store_move.MARKER).read_text())
    assert marker["moves"]["paper-ledger"]["source"].endswith("orchestrator-paper-ledger.sqlite3")
    assert marker["moves"]["market-events"]["source_bytes"] > 1000   # the report names each source with its size
    assert not list(jobs.rglob("*.tmp"))


def test_a_second_start_changes_nothing_and_a_target_is_never_overwritten(old_layout):
    assert store_move.run(old_layout["env"])["state"] == "done"
    jobs = old_layout["jobs"]
    state = jobs / "batch_scheduler" / "state.json"
    state.write_text('{"version": 1, "jobs": {"newer": {}}}', encoding="utf-8")   # the batches wrote the new place
    assert store_move.run(old_layout["env"])["state"] == "done"                      # marker: skipped
    (jobs / store_move.MARKER).unlink()                                                # even a forced re-run ...
    again = store_move.run(old_layout["env"])
    assert again["state"] == "done" and again["moves"]["batch-state"]["kept"] == 2
    assert again["moves"]["paper-ledger"] == {**again["moves"]["paper-ledger"], "copied": 0, "kept": 1}
    assert json.loads(state.read_text())["jobs"] == {"newer": {}}                      # ... keeps the newer file


def test_a_failed_copy_is_reported_and_retried_on_the_next_start(old_layout, monkeypatch):
    real = store_move.copy_tree

    def broken(source, target):
        if source.name == "batch_scheduler":
            raise OSError("disk full")
        return real(source, target)

    monkeypatch.setattr(store_move, "copy_tree", broken)
    failed = store_move.run(old_layout["env"])
    assert failed["state"] == "failed" and "disk full" in failed["moves"]["batch-state"]["error"]
    monkeypatch.setattr(store_move, "copy_tree", real)
    assert store_move.run(old_layout["env"])["state"] == "done"   # not skipped: the marker said failed
    assert (old_layout["jobs"] / "batch_scheduler" / "state.json").is_file()


def test_the_ledger_copy_includes_rows_still_in_the_wal(old_layout):
    """The SQLite backup API reads through the WAL: rows a writer committed but never checkpointed are in the copy."""
    source = old_layout["orch"] / "orchestrator-paper-ledger.sqlite3"
    writer = sqlite3.connect(source)
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("INSERT INTO paper_ledger VALUES ('2026-10-24', 'late')")
    writer.commit()
    try:
        assert Path(f"{source}-wal").stat().st_size > 0
        assert store_move.run(old_layout["env"])["state"] == "done"
    finally:
        writer.close()
    copy = sqlite3.connect(old_layout["jobs"] / "orchestrator-paper-ledger.sqlite3")
    assert copy.execute("SELECT COUNT(*) FROM paper_ledger").fetchone()[0] == 51


def test_nothing_to_move_without_the_new_places(tmp_path):
    assert store_move.run({})["state"] == "not_configured"
    env = {"MIA_JOBS_STATE_DIR": str(tmp_path / "jobs"), "ORCHESTRATOR_DB_PATH": str(tmp_path / "o" / "orchestrator.sqlite3"),
           "MIA_PAPER_LEDGER_DB": str(tmp_path / "jobs" / "l.sqlite3")}
    body = store_move.run(env)
    assert body["state"] == "done" and body["moves"]["paper-ledger"]["status"] == "no_source"   # a fresh stack


def test_the_keeper_holds_the_wal_files_a_read_only_reader_needs(tmp_path):
    """SQLite deletes -wal / -shm when the last connection closes; a reader on a read-only mount cannot recreate them."""
    path = tmp_path / "ledger.sqlite3"

    def write_and_close():
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS t (x)")
        conn.execute("INSERT INTO t VALUES (1)")
        conn.commit()
        conn.close()

    write_and_close()
    assert not Path(f"{path}-wal").exists()   # without the keeper the files are gone
    keeper = store_move.WalKeeper([path, tmp_path / "not-yet.sqlite3"])
    keeper.refresh()
    try:
        write_and_close()
        assert Path(f"{path}-wal").exists() and Path(f"{path}-shm").exists()
        keeper.refresh()   # unchanged file: the same connection is kept
    finally:
        keeper.close()


def test_the_readers_find_the_moved_files_by_the_same_variables(tmp_path, monkeypatch):
    from market_events import store as events_store
    from orchestrator.paper_ledger import ledger_path
    from replay_lab.sandbox import day_snapshot

    live = tmp_path / "orchestrator.sqlite3"
    moved = tmp_path / "jobs" / "orchestrator-paper-ledger.sqlite3"
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(live))
    monkeypatch.delenv("MIA_PAPER_LEDGER_DB", raising=False)
    assert ledger_path(live) == tmp_path / "orchestrator-paper-ledger.sqlite3"       # not set: next to it, as before
    monkeypatch.setenv("MIA_PAPER_LEDGER_DB", str(moved))
    assert ledger_path(live) == moved == day_snapshot.ledger_path(live)                # the live store: the jobs volume
    copy = tmp_path / "run" / "copy.sqlite3"
    assert ledger_path(copy) == tmp_path / "run" / "copy-paper-ledger.sqlite3"         # a copy keeps its own side file
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path / "jobs" / "market_events"))
    assert events_store.cache_dir({"cache_dir": "elsewhere"}) == tmp_path / "jobs" / "market_events" / "cache"
    monkeypatch.delenv("MARKET_EVENTS_DIR")
    assert events_store.cache_dir({"cache_dir": str(tmp_path / "c")}) == tmp_path / "c"


def test_the_budget_report_writes_into_the_jobs_volume(tmp_path, monkeypatch):
    from orchestrator import budget_report
    from orchestrator.side_stores import observability_store

    db = tmp_path / "orch" / "orchestrator.sqlite3"
    db.parent.mkdir()
    sqlite3.connect(db).close()
    observability_store(db).initialize()
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", str(db))
    monkeypatch.setenv("MIA_BUDGET_REPORT_DIR", str(tmp_path / "jobs" / "budget_reports"))
    assert budget_report.main(["--session", "2026-10-23"]) == 0
    assert (tmp_path / "jobs" / "budget_reports" / "budget-2026-10-23.json").is_file()
    assert not (db.parent / "budget_reports").exists()
