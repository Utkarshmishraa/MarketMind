"""Live 5 Nov 2026 01:19: the jobs service built tomorrow's watchlist (12 picks) into the paper-ledger file, and the
ideas service's GET /api/ideas/premarket-plan still said "not built yet" (state NONE).

Ruled out (reproduced with the service images, SQLite 3.46.1: a jobs container writing the ledger on a Docker volume,
an ideas container reading it on a READ-ONLY mount, the jobs WAL keeper open): the rows still in the -wal were visible
to the read-only reader at once, both on its long-lived pooled connection and on a fresh one. The first test below keeps
that guarantee for the pooled read path (a reader opened before another process's write).

Root cause: the plan service's off-market rule (T-2216) serves a plan built in the current quiet spell at ANY age,
marked ``rebuilding``, while one background build replaces it. Off-market is quiet for prices but not for the
after-close jobs, which write the paper-ledger file the plan reads, so the first read after the job showed the plan from
before it. Now the plan keeps a stamp of the jobs-written file (main file and -wal) and waits for the build when it
moved. Every row is SIMULATED."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from ideas import clock as clk
from ideas import premarket_plan as pp
from ideas import premarket_plan_router
from ideas import tomorrow_watchlist as tw
from ideas import tomorrow_watchlist_read as twr
from ideas.paper_ledger import PaperLedger, ledger_path
from ideas.read_flights import sqlite_stamp
from ideas.tests.test_monitor_links import at

CORE = Path(tw.__file__).resolve().parents[1]
BODY = {"target_session": "2026-10-06", "built_from": "2026-10-05", "built_at": "2026-10-05T20:30:00+05:30",
        "picks": [{"key": f"SIM{i}"} for i in range(12)]}


def _job_writes(ledger: Path) -> None:
    """The jobs CLI in its own process: writes the list and exits (as tomorrow_watchlist.main does)."""
    code = ("import sys, json; from ideas.paper_ledger import PaperLedger; from ideas import tomorrow_watchlist as tw; "
            "tw.write(PaperLedger(sys.argv[1]), json.loads(sys.argv[2]))")
    import json
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(CORE), os.environ.get("PYTHONPATH", "")])}
    subprocess.run([sys.executable, "-c", code, str(ledger), json.dumps(BODY)], check=True, env=env, cwd=str(CORE))


def _db(tmp_path, monkeypatch) -> Path:
    monkeypatch.delenv("MIA_PAPER_LEDGER_DB", raising=False)
    db = tmp_path / "orchestrator.sqlite3"
    with PaperLedger(ledger_path(db)).connect():   # the ledger exists before tonight's job (paper_ledger tables)
        pass
    return db


def test_a_reader_opened_before_another_process_writes_sees_rows_that_are_only_in_the_wal(tmp_path, monkeypatch):
    db = _db(tmp_path, monkeypatch)
    ledger = PaperLedger(ledger_path(db))
    assert twr.read(ledger) is None                  # this thread's pooled connection is open before the job runs
    _job_writes(ledger.database_path)
    wal = Path(f"{ledger.database_path}-wal")
    assert wal.is_file() and wal.stat().st_size > 0  # this reader's open connection kept the WAL: not checkpointed
    main_only = sqlite3.connect(f"file:{ledger.database_path.as_posix()}?immutable=1", uri=True)
    try:   # the main file alone has no list yet: a reader of the main file only would say NONE
        assert not main_only.execute("SELECT 1 FROM sqlite_master WHERE name='tomorrow_watchlist'").fetchone()
    finally:
        main_only.close()
    row = twr.read(ledger)
    assert row is not None and len(row["body"]["picks"]) == 12
    assert twr.read_rows(db)["row"]["body"]["target_session"] == "2026-10-06"


def test_a_wal_only_commit_moves_the_stamp(tmp_path, monkeypatch):
    db = _db(tmp_path, monkeypatch)
    path = ledger_path(db)
    before = sqlite_stamp(path)
    _job_writes(path)
    assert sqlite_stamp(path) != before
    assert premarket_plan_router.jobs_written_stamp(db) == sqlite_stamp(path)


def test_the_first_plan_read_after_the_job_shows_the_new_watchlist(tmp_path, monkeypatch):
    """Old code: off-market the plan built before the job (state NONE) was served at once, ``rebuilding``."""
    db = _db(tmp_path, monkeypatch)
    now = {"t": at("19:00")}                         # Mon 5 Oct 2026, after the F&O close: one quiet spell

    async def watchlist():
        return await asyncio.to_thread(twr.read_rows, db)

    async def scenario():
        svc = pp.PremarketPlanService({"watchlist": watchlist}, clock=lambda: now["t"],
                                      serve_while_rebuilding_seconds=1800.0,
                                      stamp=lambda: premarket_plan_router.jobs_written_stamp(db))
        first = await svc.plan()
        svc._cached = (clk.monotonic() - 3600, svc._cached[1])   # built an hour ago, still this quiet spell
        now["t"] = at("21:00")
        kept = await svc.plan()                      # nothing written since: the kept plan is served at once
        if svc._rebuild is not None:
            await svc._rebuild
        await asyncio.to_thread(_job_writes, ledger_path(db))
        svc._cached = (clk.monotonic() - 3600, svc._cached[1])
        after = await svc.plan()
        return first, kept, after

    first, kept, after = asyncio.run(scenario())
    assert first["tomorrow_watchlist"]["state"] == "NONE"
    assert kept.get("rebuilding") is True
    assert "rebuilding" not in after and after["tomorrow_watchlist"]["count"] == 12
    assert after["tomorrow_watchlist"]["state"] != "NONE"
