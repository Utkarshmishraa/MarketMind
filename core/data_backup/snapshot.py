"""Online, consistent snapshot of the Docker data root and the restore drill (C-06 / T-764, ADR-C7). Stdlib only.

    python -m data_backup.snapshot snapshot --source /data --dest /backup/<stamp>
    python -m data_backup.snapshot verify   --backup /backup/<stamp>
    python -m data_backup.snapshot drill    --backup /backup/<stamp> --scratch /scratch

Run it INSIDE the Docker VM (Run-Docker.ps1 -Action snapshot does), next to the containers that write: the databases
are in WAL mode and a reader from Windows across Docker Desktop's file sharing cannot share their lock files.

* SQLite databases are copied with the SQLite online backup API from a read-only source connection: a consistent
  snapshot taken while the services keep writing, no downtime. Each copy is checked (PRAGMA integrity_check) and its
  per-table row counts are recorded. ``-wal`` / ``-shm`` files are never copied (their content is in the snapshot).
* Every other file is copied as is. Every output file gets a SHA-256 in ``manifest.json``; ``COMPLETE`` is written
  last, only when every step succeeded.
* Refetchable caches (``SKIPPED_FILES``, T-1558) are left out: the stores of core/config/storage_stores.json marked
  ``"snapshot": {"excluded": true}`` (the market-data day-piece history cache, up to 256 MB, which the service refills
  from Kite after a restore). They are named in the manifest's ``excluded_files``.
* Secrets (Kite key/secret/session, the AIAD client token) are left out unless ``--include-secrets``, so
  deploy/docker/Copy-BackupToDrive.ps1 never carries them to the external disk: after a restore, enter them again in Settings / rerun -Action aiad-token.
* Nothing is ever deleted or overwritten: an existing destination is refused. ``drill`` restores into a scratch root
  (never the live one), re-verifies the SHA-256 of every file and the integrity and row counts of every database, and
  reports the time taken (the restore-time measurement for the RTO).
* T-1449 (owner 1 Nov 2026): backups stay plain, verified copies; the unused encryption path was deleted.

SQLite note (CLAUDE.md shared-plumbing rule): connect_db() sets WAL on the database it opens, which is a write; this
tool must not write to a live source database, so it opens sources read-only (mode=ro) with a busy timeout instead.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# The same names as deploy/docker/volume_copy.py (which runs stand-alone; tests/ops/test_t1449_backup_wiring.py
# keeps the two equal). Before, this copy lacked service-token and the Kite env names, so the nightly snapshot of the
# data root carried secrets/service-token (and Copy-BackupToDrive.ps1 took it to the external disk).
SECRET_PATTERNS = (".env", ".env.*", "*.env", "session.env", "*.key", "*.pem", "client-token", "session_token",
                   "service-token", ".kite-env-*", ".kite-session-*")
SKIPPED_DIRS = {"client-cache", "watchdog"}            # disposable build cache; the watchdog's own state
CATALOGUE = Path(__file__).resolve().parents[1] / "config" / "storage_stores.json"   # /opt/mia/config in the image


def cache_exclusions(catalogue: Path = CATALOGUE) -> dict[str, str]:
    """T-1558 (lead decision 25 Oct 2026): {path below the data root: why} of the refetchable caches the snapshot leaves
    out: the stores of the storage registry marked ``"snapshot": {"excluded": true}``, one exact file per path, as
    <volume>/<path> (the snapshot mounts each volume at /data/<its folder>; tests/ops pins folder == volume key for
    them). Their -wal/-shm/-journal files are skipped like every other database's. An unreadable registry leaves
    nothing out: a bigger snapshot is safe, a missing store is not."""
    try:
        stores = json.loads(catalogue.read_text(encoding="utf-8"))["stores"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    out = {}
    for store in stores:
        snap = store.get("snapshot") or {}
        if snap.get("excluded") is not True:
            continue
        vols = store["volume"] if isinstance(store["volume"], list) else [store["volume"]]
        for vol in vols:
            for path in store.get("paths") or []:
                if not set("*?[") & set(path):
                    out[f"{vol}/{path}"] = str(snap.get("why", ""))
    return out


SKIPPED_FILES = cache_exclusions()
SQLITE_HEADER = b"SQLite format 3\x00"
BUSY_MS = 30_000


def is_secret(name: str) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in SECRET_PATTERNS)


def is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(16) == SQLITE_HEADER
    except OSError:
        return False


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def source_files(source: Path, include_secrets: bool = False, volume: str = "") -> list[Path]:
    """The files to copy. ``volume``: the source is that ONE volume (the after-close copy mounts each volume alone), so
    the T-1558 cache paths (<volume>/<path> below the data root) are matched with that prefix."""
    out = []
    prefix = Path(volume) if volume else Path(".")
    for root, dirs, files in os.walk(source):
        rel_root = Path(root).relative_to(source)
        dirs[:] = sorted(d for d in dirs if not (rel_root == Path(".") and d in SKIPPED_DIRS))
        for name in sorted(files):
            if name.endswith(("-wal", "-shm", "-journal")):
                continue
            if not include_secrets and is_secret(name):
                continue
            if (prefix / rel_root / name).as_posix() in SKIPPED_FILES:
                continue
            out.append(Path(root) / name)
    return out


def db_facts(path: Path) -> dict:
    """integrity_check and per-table row counts of a (copied, quiescent) database."""
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=BUSY_MS / 1000)
    try:
        conn.execute(f"PRAGMA busy_timeout = {BUSY_MS}")
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        conn.close()
    return {"integrity": integrity, "rows": counts}


def backup_sqlite(src: Path, dst: Path) -> None:
    """Consistent copy of a live WAL database through the online backup API (source opened read-only)."""
    source = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=BUSY_MS / 1000)
    target = sqlite3.connect(dst)
    try:
        source.execute(f"PRAGMA busy_timeout = {BUSY_MS}")
        # T-814: ONE step (pages=-1). A stepwise copy restarts from page 1 whenever another connection writes the
        # source between steps (sqlite3_backup_step), so a database logged to every few seconds never finished.
        # One step reads one consistent WAL snapshot; the services keep writing meanwhile.
        source.backup(target, pages=-1)
        target.execute("PRAGMA journal_mode = DELETE")      # the snapshot is one self-contained file
    finally:
        target.close()
        source.close()


def _copy_one(src: Path, out: Path, rel: Path) -> dict:
    if is_sqlite(src):
        backup_sqlite(src, out)
        facts = db_facts(out)
        if facts["integrity"] != "ok":
            raise RuntimeError(f"{rel}: integrity_check of the snapshot said {facts['integrity']!r}")
        return {"path": rel.as_posix(), "kind": "sqlite", "bytes": out.stat().st_size, "sha256": sha256(out), **facts}
    shutil.copy2(src, out)
    return {"path": rel.as_posix(), "kind": "file", "bytes": out.stat().st_size, "sha256": sha256(out)}




def snapshot(source: Path, dest: Path, include_secrets: bool = False, clock=time.monotonic, volume: str = "") -> dict:
    if dest.exists():
        raise FileExistsError(f"{dest} exists: a snapshot never overwrites")
    started = clock()
    dest.mkdir(parents=True)
    entries = []
    vanished = []
    for src in source_files(source, include_secrets, volume):
        rel = src.relative_to(source)
        stored = dest / "data" / rel
        stored.parent.mkdir(parents=True, exist_ok=True)
        try:
            entries.append(_copy_one(src, stored, rel))
        except (FileNotFoundError, sqlite3.OperationalError):
            # T-1073: the live services rotate and delete files while a 5 GB snapshot runs for 20 minutes; a source file
            # gone by its turn is not data to back up. Recorded in the manifest, never silently dropped. Anything else
            # (a corrupt database, a full disk) still fails the snapshot. Review 23 Oct: a database deleted between
            # is_sqlite and connect raises sqlite3.OperationalError ("unable to open database file"), not
            # FileNotFoundError; it is vanished only when the source is really gone.
            if src.exists():
                raise
            stored.unlink(missing_ok=True)
            vanished.append(rel.as_posix())
    manifest = {"schema": 1, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": str(source),
                "includes_secrets": include_secrets, "excluded_dirs": sorted(SKIPPED_DIRS),
                "excluded_files": sorted(SKIPPED_FILES), "files": entries, "vanished": vanished,
                "databases": sum(1 for e in entries if e["kind"] == "sqlite"), "bytes": sum(e["bytes"] for e in entries),
                "seconds": round(clock() - started, 1)}
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (dest / "COMPLETE").write_text(manifest["created_at"], encoding="utf-8")
    return manifest


def verify(backup: Path, root: Path | None = None) -> dict:
    """SHA-256 of every file, integrity and row counts of every database, against the manifest. ``root``: the
    restored copy to check instead of the snapshot's own data folder."""
    if not (backup / "COMPLETE").exists():
        return {"ok": False, "problems": ["no COMPLETE marker: the snapshot did not finish"]}
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    base = root or backup / "data"
    problems: list[str] = []
    for e in manifest["files"]:
        path = base / e["path"]
        if not path.exists():
            problems.append(f"{e['path']}: missing")
            continue
        if e["kind"] == "sqlite":
            facts = db_facts(path)
            if facts["integrity"] != "ok":
                problems.append(f"{e['path']}: integrity {facts['integrity']!r}")
            if facts["rows"] != e["rows"]:
                problems.append(f"{e['path']}: row counts differ from the manifest")
        if sha256(path) != e["sha256"]:
            problems.append(f"{e['path']}: SHA-256 differs")
    return {"ok": not problems, "problems": problems, "files": len(manifest["files"]), "databases": manifest["databases"],
            "rows": sum(sum(e.get("rows", {}).values()) for e in manifest["files"])}


def drill(backup: Path, scratch: Path, clock=time.monotonic) -> dict:
    """Restore the snapshot into ``scratch`` (a NEW folder, never the live data root) and verify the restored copy."""
    if scratch.exists() and any(scratch.iterdir()):
        raise FileExistsError(f"{scratch} is not empty: the drill restores only into a new, empty folder")
    started = clock()
    if not (backup / "COMPLETE").exists():
        return {"ok": False, "problems": ["no COMPLETE marker: the snapshot did not finish"]}
    shutil.copytree(backup / "data", scratch, dirs_exist_ok=True)
    result = verify(backup, root=scratch)
    result["restore_seconds"] = round(clock() - started, 1)
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("--source", required=True)
    s.add_argument("--dest", required=True)
    s.add_argument("--include-secrets", action="store_true")
    s.add_argument("--volume", default="", help="T-1558: the source is this one volume (key), not the whole data root")
    v = sub.add_parser("verify")
    v.add_argument("--backup", required=True)
    d = sub.add_parser("drill")
    d.add_argument("--backup", required=True)
    d.add_argument("--scratch", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "snapshot":
        m = snapshot(Path(args.source), Path(args.dest), args.include_secrets, volume=args.volume)
        print(json.dumps({"snapshot": args.dest, "files": len(m["files"]), "databases": m["databases"],
                          "bytes": m["bytes"], "seconds": m["seconds"], "includes_secrets": m["includes_secrets"]}))
        return 0
    if args.cmd == "verify":
        result = verify(Path(args.backup))
    else:
        result = drill(Path(args.backup), Path(args.scratch))
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
