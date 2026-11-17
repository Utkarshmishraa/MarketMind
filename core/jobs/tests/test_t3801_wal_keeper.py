"""T-3801 review B1: the ideas service reads the jump-risk store and the company research store from its READ-ONLY
jobs-state mount. Their writers are short after-close jobs: when the last connection closes, SQLite deletes the -wal /
-shm files, and a reader that may not create them (read-only open, as on the mount) fails "unable to open database
file" (verified 24 Oct 2026, sqlite_pool.hold_open). The test runs as root on a writable folder, where SQLite may
recreate the files, so it checks the files themselves: gone when no connection is held, kept while the loop's keeper
holds one. Fails on the old code: the jobs loop's keeper held the paper ledger only (no read_only_wal_paths)."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from fundamentals.records import Company
from fundamentals.store import Store
from ideas.jump_risk.store import JumpRiskStore
from jobs import store_move
from shared.observability.sqlite_pool import close_thread

NOW = datetime.fromisoformat("2026-11-17T16:30:00+05:30")


def read_only_count(path: Path, table: str) -> int:
    """A read that may not create -wal / -shm (mode=ro), as the ideas service's read on its read-only mount."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def write_both(state: Path) -> tuple[Path, Path]:
    """One run of each writer (the real stores), then the job's process ends: its pooled connections close."""
    jump = JumpRiskStore()
    jump.put_run(session="2026-11-17", built_at=NOW.isoformat(), rows=[], settings={}, notes=[])
    Store().upsert_company(Company(nse_symbol="BEL", name="Bharat Electronics Limited"), NOW)
    close_thread()
    return state / "jump_risk" / "jump_risk.sqlite3", state / "fundamentals" / "fundamentals.sqlite3"


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_JOBS_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("MIA_PAPER_LEDGER_DB", str(tmp_path / "ledger.sqlite3"))
    for name in ("JUMP_RISK_DB", "MM_FUNDAMENTALS_DB"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def test_the_keeper_holds_both_research_stores_beside_the_paper_ledger(state):
    assert store_move.read_only_wal_paths() == [str(state / "ledger.sqlite3"), str(state / "jump_risk" / "jump_risk.sqlite3"),
                                                str(state / "fundamentals" / "fundamentals.sqlite3")]


def test_the_wal_files_stay_after_each_writer_ends_while_the_keeper_holds_them(state):
    jump, companies = write_both(state)
    for path in (jump, companies):
        assert not Path(f"{path}-shm").exists()                             # the writer ended: SQLite removed it
    keeper = store_move.WalKeeper(store_move.read_only_wal_paths())
    try:
        keeper.refresh()
        write_both(state)                                                   # the next night's run ends again
        for path in (jump, companies):
            assert Path(f"{path}-wal").exists() and Path(f"{path}-shm").exists()
        assert read_only_count(jump, "jump_risk_run") == 2
        assert read_only_count(companies, "company") == 1
    finally:
        keeper.close()
