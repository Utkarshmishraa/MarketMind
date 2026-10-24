"""T-1649: give the space the hourly Operations prune frees back to the disk (orchestrator-observability.sqlite3).

    python -m market_observability.compaction --db /v/orchestrator-observability.sqlite3 --tmp /v/.compact-tmp \
        --min-free-mb 200 --min-free-ratio 0.2

Why: the prune (T-1630, archive-before-prune) DELETEs rows, and a SQLite file never shrinks by itself: with the default
auto_vacuum=NONE the freed pages go on the freelist and the file keeps its peak size (~0.9-1.2 GB) for good
(https://sqlite.org/lang_vacuum.html). What this does, once per run, off the hot path (deploy/docker/Nightly-Snapshot.ps1
runs it in a throwaway container right after the 04:30 snapshot verified, outside market hours, under the Run-Docker
lock; the decisions service keeps running):

* auto_vacuum already INCREMENTAL (after the first compaction): ``PRAGMA incremental_vacuum`` returns every free page
  to the file system. No temporary copy, no full rewrite (https://sqlite.org/pragma.html#pragma_incremental_vacuum).
* auto_vacuum NONE and enough free space to be worth it (``--min-free-mb`` AND ``--min-free-ratio`` of the file): ONE
  full ``VACUUM`` that also switches the file to auto_vacuum=INCREMENTAL (the switch takes effect only through a
  VACUUM, https://sqlite.org/pragma.html#pragma_auto_vacuum), so every later run is the cheap incremental one.
  Size check first: VACUUM builds a temporary copy of the live pages in ``--tmp`` (SQLITE_TMPDIR; the container's
  /tmp is a 64 MB tmpfs) and, in WAL mode, writes the new file through the WAL, so both the --tmp file system and the
  database's own need at least the live size plus 10 % free, or nothing is done.
* WAL aware: the file is opened through the shared pool (WAL, busy_timeout, journal_size_limit 64 MiB); the service's
  writers wait at most their busy_timeout while it runs; ``PRAGMA wal_checkpoint(TRUNCATE)`` afterwards folds the WAL
  (which grew to the new file's size) back and truncates it.
* Below the thresholds (nothing pruned yet, before ~29 Oct) it does nothing and says why.

Prints one JSON line (action, reason, bytes before/after, seconds). Exit 0 done or skipped, 1 failed.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

from market_observability.sqlite_pool import close_all, pooled_connection

AUTO_VACUUM_INCREMENTAL = 2          # PRAGMA auto_vacuum: 0 NONE, 1 FULL, 2 INCREMENTAL
DISK_MARGIN = 1.10                   # live pages x this must be free on --tmp and beside the database
BUSY_MS = 60_000                     # wait out a service write in progress before starting


def _files_bytes(db: Path) -> int:
    return sum(p.stat().st_size for p in (db, Path(f"{db}-wal")) if p.exists())


def facts(conn) -> dict:
    page = conn.execute("PRAGMA page_size").fetchone()[0]
    pages = conn.execute("PRAGMA page_count").fetchone()[0]
    free = conn.execute("PRAGMA freelist_count").fetchone()[0]
    return {"page_size": page, "pages": pages, "free_pages": free, "free_bytes": free * page,
            "live_bytes": (pages - free) * page, "auto_vacuum": conn.execute("PRAGMA auto_vacuum").fetchone()[0]}


def decide(f: dict, file_bytes: int, min_free_mb: float, min_free_ratio: float, tmp_free: int, db_free: int) -> tuple[str, str]:
    """(action, reason): 'incremental', 'vacuum' or 'skip'."""
    if f["auto_vacuum"] == AUTO_VACUUM_INCREMENTAL:
        if not f["free_pages"]:
            return "skip", "auto_vacuum is incremental and no page is free"
        return "incremental", f"{f['free_pages']} free pages returned without a rewrite"
    worth = f["free_bytes"] >= min_free_mb * 1_000_000 and f["free_bytes"] >= min_free_ratio * max(file_bytes, 1)
    if not worth:
        return "skip", (f"free {f['free_bytes'] / 1e6:.0f} MB of {file_bytes / 1e6:.0f} MB is below "
                        f"{min_free_mb:.0f} MB and {min_free_ratio:.0%}: not worth a rewrite yet")
    need = int(f["live_bytes"] * DISK_MARGIN)
    if tmp_free < need or db_free < need:
        return "skip", (f"not enough disk for the rewrite: needs {need / 1e6:.0f} MB free on the temp folder "
                        f"({tmp_free / 1e6:.0f} MB) and beside the database ({db_free / 1e6:.0f} MB)")
    return "vacuum", f"one full VACUUM frees {f['free_bytes'] / 1e6:.0f} MB and switches to incremental auto_vacuum"


def compact(db: Path, tmp: Path, min_free_mb: float, min_free_ratio: float, clock=time.monotonic) -> dict:
    db, tmp = Path(db), Path(tmp)
    if not db.is_file():
        return {"ok": False, "action": "skip", "reason": f"{db} does not exist"}
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ["SQLITE_TMPDIR"] = str(tmp)            # this process only: VACUUM's temporary copy goes here
    before = _files_bytes(db)
    started = clock()
    with pooled_connection(db, busy_ms=BUSY_MS) as conn:
        f = facts(conn)
        action, reason = decide(f, db.stat().st_size, min_free_mb, min_free_ratio,
                                shutil.disk_usage(tmp).free, shutil.disk_usage(db.parent).free)
    if action != "skip":
        with pooled_connection(db, busy_ms=BUSY_MS) as conn:
            if action == "vacuum":
                conn.execute(f"PRAGMA auto_vacuum = {AUTO_VACUUM_INCREMENTAL}")
                conn.execute("VACUUM")
            else:
                # executescript steps the pragma to completion; Python's execute() steps it once, which frees ONE page
                # per call (measured: 500 free pages -> 499)
                conn.executescript("PRAGMA incremental_vacuum;")
        with pooled_connection(db, busy_ms=BUSY_MS) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            after_facts = facts(conn)
    else:
        after_facts = f
    close_all()
    for leftover in tmp.iterdir():                    # SQLite deletes its temp file; never leave one behind
        leftover.unlink()
    tmp.rmdir()
    return {"ok": True, "action": action, "reason": reason, "bytes_before": before, "bytes_after": _files_bytes(db),
            "free_pages_before": f["free_pages"], "free_pages_after": after_facts["free_pages"],
            "auto_vacuum": after_facts["auto_vacuum"], "seconds": round(clock() - started, 1)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--tmp", required=True, help="temporary folder on a disk with room for the live pages")
    ap.add_argument("--min-free-mb", type=float, required=True)
    ap.add_argument("--min-free-ratio", type=float, required=True)
    args = ap.parse_args(argv)
    try:
        result = compact(Path(args.db), Path(args.tmp), args.min_free_mb, args.min_free_ratio)
    except Exception as exc:                          # reported to the nightly log; the database is left as it was
        result = {"ok": False, "action": "failed", "reason": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
