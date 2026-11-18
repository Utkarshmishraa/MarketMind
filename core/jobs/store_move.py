"""T-1640: the jobs service writes only its own store (the jobs-owned volume, ``MIA_JOBS_STATE_DIR``).

Before, the jobs batches wrote into the volumes of decisions and market-data: the paper-ledger side file (paper_ledger,
paper_replay, alert_review, held_track), the batch scheduler state (state.json, results/), the market events store
(ban list, corporate events, NSE response cache, the NIFTY 50 runtime list), the evening budget reports and the
nightly market-data archive. Their new places are the environment variables of compose.yaml (jobs, and read-only in the
services that read them); this module copies the files that already exist from the old places, ONCE, when the
scheduler loop starts and before any batch runs:

- never deletes, moves or changes a source file: the old files stay until the owner removes them (the marker below
  names each source with its size);
- never overwrites a target file: a file already at the new place is kept as it is (so a second run, or a run after
  the batches wrote the new place, changes nothing);
- each file is copied to a temporary name, checked (SHA-256 for plain files; integrity_check and equal row counts per
  table for the SQLite ledger, copied with the SQLite backup API from a read-only connection) and only then renamed;
- the result is written to ``<MIA_JOBS_STATE_DIR>/moved-T-1640.json``. ``state: done`` = every move verified (a later
  start skips the copy); ``failed`` = the loop refuses to start (fail closed: an empty batch state would re-run the
  missed sessions), and the next start tries again where it stopped.

The paper-ledger reader (decisions) mounts the jobs volume read-only, and a read-only reader cannot create a WAL
database's -wal / -shm files. ``WalKeeper`` holds one idle connection to the ledger for the life of the loop, so those
files stay (shared.observability.sqlite_pool.hold_open). No Kite, no network, never an order.

    python -m jobs.store_move            # the same copy by hand (idempotent); prints the result
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from shared.data_dirs import IDEAS_DATA_DIR   # T-2519: the one list of the data folders

_log = logging.getLogger("jobs.store_move")

ROOT_ENV = "MIA_JOBS_STATE_DIR"
MARKER = "moved-T-1640.json"
SQLITE, TREE = "sqlite", "tree"


@dataclass(frozen=True)
class Move:
    name: str
    kind: str          # SQLITE (one database file) or TREE (a folder, every file below it)
    source: Path
    target: Path


def _env(env, name: str) -> str:
    return str(env.get(name) or "").strip()


def planned_moves(env=None) -> list[Move]:
    """The moves this deployment needs: a new place set in the environment that differs from the old one."""
    env = os.environ if env is None else env
    out: list[Move] = []
    db = _env(env, "ORCHESTRATOR_DB_PATH")
    if db:
        from ideas.side_stores import side_path   # the old place: the side-store naming rule next to the db
        old_folder = Path(db).parent
        candidates = [
            ("paper-ledger", SQLITE, side_path(db, "paper-ledger"), _env(env, "MIA_PAPER_LEDGER_DB")),
            ("batch-state", TREE, old_folder / "batch_scheduler",   # the pre-T-1640 data folder name (data: kept)
             str(Path(_env(env, "BATCH_SCHEDULER_STATE")).parent) if _env(env, "BATCH_SCHEDULER_STATE") else ""),
            ("budget-reports", TREE, old_folder / "budget_reports", _env(env, "MIA_BUDGET_REPORT_DIR")),
        ]
    else:
        candidates = []
    from market_events.repository import load_config, resolve   # the configured place, before MARKET_EVENTS_DIR moved it
    events = resolve(load_config().get("data_dir") or IDEAS_DATA_DIR / "market_events")
    candidates.append(("market-events", TREE, events, _env(env, "MARKET_EVENTS_DIR")))
    if _env(env, "INSIGHT_DATA_CACHE"):   # market_data.archive default: <INSIGHT_DATA_CACHE>/archive
        candidates.append(("archive", TREE, Path(_env(env, "INSIGHT_DATA_CACHE")) / "archive", _env(env, "MIA_ARCHIVE_DIR")))
    for name, kind, source, target in candidates:
        if target and os.path.abspath(source) != os.path.abspath(target):
            out.append(Move(name, kind, Path(source), Path(target)))
    return out


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _tmp(target: Path) -> Path:
    return target.with_name(f".{target.name}.t1640-{os.getpid()}.tmp")


def copy_tree(source: Path, target: Path) -> dict:
    """Copy every file below ``source`` that is not yet below ``target``; returns counts and the source size."""
    files = copied = kept = 0
    size = 0
    for path in sorted(p for p in source.rglob("*") if p.is_file() and not p.is_symlink()):
        files += 1
        size += path.stat().st_size
        dest = target / path.relative_to(source)
        if dest.exists():
            kept += 1
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = _tmp(dest)
        shutil.copy2(path, tmp)
        if _sha256(tmp) != _sha256(path):
            tmp.unlink(missing_ok=True)
            raise OSError(f"copy of {path} differs from its source")
        os.replace(tmp, dest)
        copied += 1
    return {"source_files": files, "source_bytes": size, "copied": copied, "kept": kept}


def _read_only(path: Path) -> sqlite3.Connection:
    """A read-only connection to ``path``, which sits on a read-only mount in the deployment and whose writers have
    moved to the new place. Without a non-empty -wal the main file is the whole database: open it immutable (SQLite
    then creates no -wal / -shm next to the source, and a read-only mount could not take them anyway). A non-empty -wal
    (a writer stopped before its checkpoint) is never ignored: a normal read-only connection reads through it."""
    wal = Path(f"{path}-wal")
    if wal.exists() and wal.stat().st_size > 0:
        return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=30)
    return sqlite3.connect(f"{path.as_uri()}?immutable=1", uri=True)


def _counts(conn: sqlite3.Connection) -> dict:
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}


def copy_sqlite(source: Path, target: Path) -> dict:
    """Copy one SQLite database with the backup API (a consistent copy), unless ``target`` exists already."""
    size = source.stat().st_size
    if target.exists():
        return {"source_files": 1, "source_bytes": size, "copied": 0, "kept": 1}
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp(target)
    tmp.unlink(missing_ok=True)
    src = _read_only(source)
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode = WAL")
            check = dst.execute("PRAGMA integrity_check").fetchone()[0]
            same = _counts(dst) == _counts(src)
        finally:
            dst.close()
    finally:
        src.close()
    if check != "ok" or not same:
        for leftover in (tmp, Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
            leftover.unlink(missing_ok=True)
        raise sqlite3.DatabaseError(f"copy of {source} failed its check (integrity {check!r}, same row counts {same})")
    os.replace(tmp, target)
    return {"source_files": 1, "source_bytes": size, "copied": 1, "kept": 0}


def _write_marker(path: Path, body: dict) -> None:
    tmp = _tmp(path)
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def run(env=None, now=None) -> dict:
    """Copy what is missing at the new places, once; returns the marker body (also written to the jobs volume)."""
    env = os.environ if env is None else env
    root = _env(env, ROOT_ENV)
    if not root:
        return {"state": "not_configured", "moves": {}}
    marker = Path(root) / MARKER
    try:
        previous = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = None
    if isinstance(previous, dict) and previous.get("state") == "done":
        return previous
    moves: dict = {}
    for move in planned_moves(env):
        entry = {"kind": move.kind, "source": str(move.source), "target": str(move.target)}
        try:
            if not move.source.exists():
                entry["status"] = "no_source"
            else:
                entry.update((copy_sqlite if move.kind == SQLITE else copy_tree)(move.source, move.target))
                entry["status"] = "verified"
        except (OSError, sqlite3.Error) as exc:
            entry["status"], entry["error"] = "failed", f"{type(exc).__name__}: {exc}"[:300]
        moves[move.name] = entry
    body = {"ticket": "T-1640", "state": "failed" if any(m["status"] == "failed" for m in moves.values()) else "done",
            "at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"), "moves": moves,
            "sources_kept": "the old files are never deleted by this copy; the owner removes them"}
    Path(root).mkdir(parents=True, exist_ok=True)
    _write_marker(marker, body)
    level = logging.ERROR if body["state"] == "failed" else logging.INFO
    _log.log(level, "jobs_store_move", extra={"log_event": "jobs_store_move", "log_fields": {
        "state": body["state"], **{f"{k}_status": v["status"] for k, v in moves.items()},
        **{f"{k}_copied": v.get("copied") for k, v in moves.items()}}})
    return body


def read_only_wal_paths() -> list[str]:
    """The jobs-state WAL databases another service reads from a READ-ONLY mount, so the jobs loop's keeper holds them
    open: the paper ledger (T-1640) and, T-3801, the jump-risk store and the company research store (both written by a
    short after-close job; without a held connection SQLite deletes their -wal / -shm when the job ends and the ideas
    reader cannot create them: "unable to open database file"). Each path by its owner's one path rule."""
    from fundamentals.store import db_path as fundamentals_db
    from ideas.jump_risk.store import db_path as jump_risk_db
    return [os.getenv("MIA_PAPER_LEDGER_DB", "").strip(), str(jump_risk_db()), str(fundamentals_db())]


class WalKeeper:
    """One idle connection per WAL database that read-only readers open (read_only_wal_paths); reopened when the file
    appears or is replaced (a restore). ``refresh`` is cheap (one stat per file) and runs every loop tick."""

    def __init__(self, paths) -> None:
        self.paths = [Path(p) for p in paths if p]
        self._held: dict[Path, tuple[tuple[int, int], sqlite3.Connection]] = {}

    def refresh(self) -> None:
        from shared.observability.sqlite_pool import hold_open
        for path in self.paths:
            try:
                st = path.stat()
            except FileNotFoundError:
                continue
            ident = (st.st_dev, st.st_ino)
            held = self._held.get(path)
            if held and held[0] == ident:
                continue
            if held:
                held[1].close()
            try:
                self._held[path] = (ident, hold_open(path))
            except (OSError, sqlite3.Error) as exc:
                self._held.pop(path, None)
                _log.warning("jobs_wal_keeper_failed path=%s error=%s", path, type(exc).__name__)

    def close(self) -> None:
        for _, conn in self._held.values():
            conn.close()
        self._held.clear()


def main(argv=None) -> int:
    body = run()
    print(json.dumps(body, indent=1, sort_keys=True))
    return 1 if body["state"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
