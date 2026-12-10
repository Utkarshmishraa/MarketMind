"""Online, consistent snapshot of the Docker data root and the restore drill (C-06 / T-764, ADR-C7). Stdlib only.

    python -m data_backup.snapshot snapshot --source /data --dest /backup/<stamp>
    python -m data_backup.snapshot verify   --backup /backup/<stamp>
    python -m data_backup.snapshot drill    --backup /backup/<stamp> [--scratch /scratch]
    python -m data_backup.snapshot external-drill --target E:/MarketMind-Backups [--every-days 7] [--force]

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
* Secrets (Kite key/secret/session, the ai client token) are left out unless ``--include-secrets``, so
  deploy/docker/Copy-BackupToDrive.ps1 never carries them to the external disk: after a restore, enter them again in Settings / rerun -Action aiad-token.
* Nothing is ever deleted or overwritten: an existing destination is refused. ``drill`` restores into a scratch root
  (never the live one), re-verifies the SHA-256 of every file and the integrity and row counts of every database, and
  reports the time taken (the restore-time measurement for the RTO).
* T-1449 (owner 1 Nov 2026): backups stay plain, verified copies; the unused encryption path was deleted.
* T-3028 (owner 6 Nov 2026: the daily copies were full ~12 GB trees): ``--base <previous verified copy>`` makes a copy
  INCREMENTAL. Each source file's own SHA-256 (a database: its file plus its -wal) is recorded as ``source_sha256``; a
  file whose source SHA-256 equals the base's entry is not copied again but HARD-LINKED to the base's stored file (the
  same bytes that verified then; checked 6 Nov 2026: a link made through a Docker Desktop bind mount is a real NTFS hard
  link, ``fsutil hardlink list``), so every copy stays a full restorable tree and deleting an older copy frees only its
  own files. A link that cannot be made falls back to a copy (counted in ``link_fallbacks``).
* Compression (stdlib gzip level 1; the image's Python 3.11 has no zstd module): a copied SQLite database and text
  files (COMPRESS_SUFFIXES) are stored as ``<path>.gz`` (``stored``); ``sha256`` is the stored file's, ``raw_sha256``
  the original bytes'. Parquet, gzip and other already compressed files are copied as they are. ``verify`` checks the
  stored file and that it decompresses to exactly ``raw_sha256``: the bytes whose integrity_check and row counts passed
  when the copy was made (integrity and counts are functions of those bytes). The ``drill`` restores every file to its
  original name (decompressed) and re-runs integrity and row counts on the restored databases, as before.

T-3541 (review 14 Nov 2026): the drill above runs on the D: snapshot; the external drive's copy
(deploy/docker/Copy-BackupToDrive.ps1) was only checked by SHA-256. ``external-drill`` restores the NEWEST completed copy
on the drive itself (a folder with COPIED_FROM, never a .partial) into a new scratch folder (default on that drive, never
the live data root and never inside the copy), runs the same verify on the restored tree (every file's bytes, integrity
and row counts of every database) and checks the expected files (each manifest finished and listing files), then writes
its own receipt next to the copies (``restore-drill.json``, history in ``restore-drill.jsonl``). The copy is only read.
It runs off-market only (shared.session ``quiet_since``, between manifests too), at most every ``--every-days`` days
after a passed drill (a failed one is tried again the next night); a passed drill's scratch folder is deleted, a failed
one is kept for inspection (only the newest; an older one this tool made is deleted first).
16 Nov 2026 (committee review: a restore from the drive was never proven): it drills the newest completed copy of EACH
kind on the drive (``<PC>-snapshot-<stamp>`` and ``<PC>-volume-backup-<day>``), one after the other, each restored tree
deleted once it passed (so the scratch disk needs room for the largest one only); the receipt lists every kind in
``copies`` and passes only when every kind passed. The volume backup is the one a recovery of the live databases uses.

SQLite note (CLAUDE.md shared-plumbing rule): connect_db() sets WAL on the database it opens, which is a write; this
tool must not write to a live source database, so it opens sources read-only (mode=ro) with a busy timeout instead.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.disk_room import external_restore_root, restore_room

# The same names as deploy/docker/volume_copy.py (which runs stand-alone; tests/ops/test_t1449_backup_wiring.py
# keeps the two equal). Before, this copy lacked service-token and the Kite env names, so the nightly snapshot of the
# data root carried secrets/service-token (and Copy-BackupToDrive.ps1 took it to the external disk).
SECRET_PATTERNS = (".env", ".env.*", "*.env", "session.env", "*.key", "*.pem", "client-token", "session_token",
                   "service-token", "telemetry-token", ".kite-env-*", ".kite-session-*")
# disposable build cache; the watchdog's own state; T-3028: the Kite archive outbox, the compressed copy of every
# session that Mirror-Archive.ps1 keeps on D: and verifies on the external drive itself (copying it nightly would only
# repeat what is already on that drive twice)
SKIPPED_DIRS = {"client-cache", "watchdog", "archive-outbox"}
CATALOGUE = Path(__file__).resolve().parents[1] / "config" / "storage_stores.json"   # /opt/core/config in the image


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


def backup_exclusions(catalogue: Path = CATALOGUE) -> dict[str, str]:
    """Storage audit 16 Nov 2026 (P2): {<volume>/<glob>: why} of the stores whose ``snapshot`` entry names ``paths``:
    files the after-close backup and the nightly snapshot leave out because they reach the external drive by another
    path (the raw capture originals, through the Kite archive) or are read by nothing, or (owner 9 Dec 2026) can be
    fetched again (Kite candle caches; fo_eod, rebuilt from the bhavcopy zips Mirror-Archive.ps1 keeps on E:). ``**`` matches any depth. Same
    reading rule as ``cache_exclusions``."""
    try:
        stores = json.loads(catalogue.read_text(encoding="utf-8"))["stores"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    out = {}
    for store in stores:
        snap = store.get("snapshot") or {}
        if snap.get("excluded") is not True or not snap.get("paths"):
            continue
        vols = store["volume"] if isinstance(store["volume"], list) else [store["volume"]]
        for vol in vols:
            for path in snap["paths"]:
                out[f"{vol}/{path}".replace("**", "*")] = str(snap.get("why", ""))
    return out


SKIPPED_FILES = cache_exclusions()
SKIPPED_PATTERNS = backup_exclusions()
SQLITE_HEADER = b"SQLite format 3\x00"
BUSY_MS = 30_000
# T-3028: stored gzip-compressed, level 1. Measured 6 Nov 2026 on the 5 Nov after-close copy (12.76 GB, sampled per
# file): SQLite 4.93 -> 1.16 GB, text (tapes, spool ndjson, json) 4.44 -> 0.89 GB, the rest (Parquet etc., 3.38 GB)
# not compressible; gzip-1 ran at ~149 MB/s on one core. Anything else is copied as is.
COMPRESS_SUFFIXES = (".ndjson", ".jsonl", ".json", ".csv", ".txt", ".log", ".md")
GZIP_LEVEL = 1
GZ = ".gz"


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
            rel = (prefix / rel_root / name).as_posix()
            if rel in SKIPPED_FILES or any(fnmatch.fnmatchcase(rel, p) for p in SKIPPED_PATTERNS):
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


def source_sha256(src: Path, sqlite: bool) -> str:
    """T-3028: what the source holds now: its own SHA-256, for a database also its -wal (the pages not yet checkpointed)."""
    digest = sha256(src)
    wal = Path(f"{src}-wal")
    if sqlite and wal.is_file() and wal.stat().st_size:
        digest = hashlib.sha256(f"{digest}:{sha256(wal)}".encode()).hexdigest()
    return digest


def gzip_file(raw: Path, out: Path) -> None:
    import gzip
    with raw.open("rb") as fh, out.open("wb") as dst:
        with gzip.GzipFile(filename="", mode="wb", fileobj=dst, compresslevel=GZIP_LEVEL, mtime=0) as gz:
            shutil.copyfileobj(fh, gz, 1 << 20)


def gunzip_sha256(path: Path) -> str:
    import gzip
    h = hashlib.sha256()
    with gzip.open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def compressible(path: Path, sqlite: bool) -> bool:
    return sqlite or path.suffix.lower() in COMPRESS_SUFFIXES


def _copy_one(src: Path, out: Path, rel: Path, compress: bool = False, fingerprint: str | None = None) -> dict:
    kind = "sqlite" if is_sqlite(src) else "file"
    if fingerprint is None:   # taken BEFORE the copy: a write meanwhile makes the next run's fingerprint differ
        fingerprint = source_sha256(src, kind == "sqlite")
    if kind == "sqlite":
        backup_sqlite(src, out)
        facts = db_facts(out)
        if facts["integrity"] != "ok":
            raise RuntimeError(f"{rel}: integrity_check of the snapshot said {facts['integrity']!r}")
    else:
        shutil.copy2(src, out)
        facts = {}
    entry = {"path": rel.as_posix(), "kind": kind, "bytes": out.stat().st_size, "sha256": sha256(out),
             "source_sha256": fingerprint, **facts}
    if compress and compressible(src, kind == "sqlite"):
        packed = out.with_name(out.name + GZ)
        gzip_file(out, packed)
        out.unlink()
        entry.update({"stored": rel.as_posix() + GZ, "raw_bytes": entry["bytes"], "raw_sha256": entry["sha256"],
                      "bytes": packed.stat().st_size, "sha256": sha256(packed)})
    return entry


def base_entries(base: Path | None) -> dict[str, dict]:
    """T-3028: {path: entry} of a previous VERIFIED copy (COMPLETE, manifest), or {} (then everything is copied)."""
    if base is None or not (base / "COMPLETE").exists():
        return {}
    try:
        manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {e["path"]: e for e in manifest.get("files") or [] if e.get("source_sha256")}


def _reuse(fingerprint: str, stored: Path, previous: dict, base: Path) -> tuple[dict | None, bool]:
    """(entry, linked) when the source is unchanged since ``previous`` (same ``source_sha256``): the base's stored
    file, hard-linked (or copied when a link cannot be made); (None, False) when it changed."""
    if fingerprint != previous["source_sha256"]:
        return None, False
    old = base / "data" / previous.get("stored", previous["path"])
    if not old.is_file():
        return None, False
    target = stored.with_name(stored.name + GZ) if previous.get("stored") else stored
    try:
        os.link(old, target)
        linked = True
    except OSError:
        shutil.copy2(old, target)
        linked = False
    return {**previous, "reused": True}, linked


def snapshot(source: Path, dest: Path, include_secrets: bool = False, clock=time.monotonic, volume: str = "",
             base: Path | None = None, compress: bool = False) -> dict:
    if dest.exists():
        raise FileExistsError(f"{dest} exists: a snapshot never overwrites")
    started = clock()
    dest.mkdir(parents=True)
    entries = []
    vanished = []
    previous = base_entries(base)
    linked = fallbacks = 0
    files = source_files(source, include_secrets, volume)
    # lead review 6 Nov: a stored "<path>.gz" must never take the name of another source file (x.json next to
    # x.json.gz): such a file is stored as it is, uncompressed, and a base copy stored under that name is not reused
    taken = {src.relative_to(source).as_posix() for src in files}
    for src in files:
        rel = src.relative_to(source)
        stored = dest / "data" / rel
        stored.parent.mkdir(parents=True, exist_ok=True)
        clash = rel.as_posix() + GZ in taken
        try:
            old = previous.get(rel.as_posix())
            if old is not None and clash and old.get("stored"):
                old = None
            fingerprint = None
            if old is not None:
                fingerprint = source_sha256(src, is_sqlite(src))
                entry, was_linked = _reuse(fingerprint, stored, old, base)
                if entry is not None:
                    entries.append(entry)
                    linked += was_linked
                    fallbacks += not was_linked
                    continue
            entries.append(_copy_one(src, stored, rel, compress and not clash, fingerprint))
        except (FileNotFoundError, sqlite3.OperationalError):
            # T-1073: the live services rotate and delete files while a 5 GB snapshot runs for 20 minutes; a source file
            # gone by its turn is not data to back up. Recorded in the manifest, never silently dropped. Anything else
            # (a corrupt database, a full disk) still fails the snapshot. Review 23 Oct: a database deleted between
            # is_sqlite and connect raises sqlite3.OperationalError ("unable to open database file"), not
            # FileNotFoundError; it is vanished only when the source is really gone.
            if src.exists():
                raise
            stored.unlink(missing_ok=True)
            stored.with_name(stored.name + GZ).unlink(missing_ok=True)
            vanished.append(rel.as_posix())
    manifest = {"schema": 1, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": str(source),
                "includes_secrets": include_secrets, "excluded_dirs": sorted(SKIPPED_DIRS),
                "excluded_files": sorted(SKIPPED_FILES), "excluded_patterns": sorted(SKIPPED_PATTERNS), "files": entries, "vanished": vanished,
                "databases": sum(1 for e in entries if e["kind"] == "sqlite"), "bytes": sum(e["bytes"] for e in entries),
                "seconds": round(clock() - started, 1),
                # T-3028: what this copy wrote itself (the rest are hard links to the base's verified files)
                "base": str(base) if previous else None, "compressed": bool(compress),
                "reused_files": sum(1 for e in entries if e.get("reused")), "linked_files": linked,
                "link_fallbacks": fallbacks,
                "written_bytes": sum(e["bytes"] for e in entries if not e.get("reused")),
                "raw_bytes": sum(e.get("raw_bytes", e["bytes"]) for e in entries)}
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
        # T-3028: in the copy a compressed entry is its stored .gz; a restored tree (root) holds the original file
        packed = root is None and bool(e.get("stored"))
        path = base / (e["stored"] if packed else e["path"])
        if not path.exists():
            problems.append(f"{e['path']}: missing")
            continue
        if packed:
            if sha256(path) != e["sha256"]:
                problems.append(f"{e['path']}: SHA-256 of the stored copy differs")
            elif gunzip_sha256(path) != e["raw_sha256"]:
                problems.append(f"{e['path']}: does not decompress to the bytes that were checked")
            continue
        if e["kind"] == "sqlite":
            facts = db_facts(path)
            if facts["integrity"] != "ok":
                problems.append(f"{e['path']}: integrity {facts['integrity']!r}")
            if facts["rows"] != e["rows"]:
                problems.append(f"{e['path']}: row counts differ from the manifest")
        if sha256(path) != e.get("raw_sha256", e["sha256"]):
            problems.append(f"{e['path']}: SHA-256 differs")
    return {"ok": not problems, "problems": problems, "files": len(manifest["files"]), "databases": manifest["databases"],
            "rows": sum(sum(e.get("rows", {}).values()) for e in manifest["files"])}


def drill(backup: Path, scratch: Path, clock=time.monotonic, floor_gb: float | None = None) -> dict:
    """Restore the snapshot into ``scratch`` (a NEW folder, never the live data root) and verify the restored copy.
    Refused before anything is written (``refused`` in the result) when it would leave a drive under the free-space
    floor (``restore_room``)."""
    if scratch.exists() and any(scratch.iterdir()):
        raise FileExistsError(f"{scratch} is not empty: the drill restores only into a new, empty folder")
    started = clock()
    if not (backup / "COMPLETE").exists():
        return {"ok": False, "problems": ["no COMPLETE marker: the snapshot did not finish"]}
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    need = sum(e.get("raw_bytes", e.get("bytes", 0)) for e in manifest["files"])
    refusal = restore_room(scratch, need, floor_gb, external=external_restore_root())
    if refusal:
        return {"ok": False, "refused": True, "problems": [refusal]}
    import gzip
    import zlib
    unreadable = []
    for e in manifest["files"]:   # T-3028: every file back under its original name, decompressed
        target = scratch / e["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        stored = backup / "data" / e.get("stored", e["path"])
        if not stored.exists():
            continue   # verify reports it missing
        if e.get("stored"):
            # 16 Nov 2026: a damaged compressed copy (bit rot on the drive) raised here and the drill ended with no
            # receipt; it is a finding of the drill, named, and the restore goes on with the next file
            try:
                with gzip.open(stored, "rb") as fh, target.open("wb") as out:
                    shutil.copyfileobj(fh, out, 1 << 20)
            except (OSError, EOFError, zlib.error) as exc:
                unreadable.append(f"{e['path']}: the stored copy does not decompress ({type(exc).__name__})")
        else:
            shutil.copy2(stored, target)
    result = verify(backup, root=scratch)
    if unreadable:
        result["problems"] = unreadable + result["problems"]
        result["ok"] = False
    result["restore_seconds"] = round(clock() - started, 1)
    return result


DRILL_RECEIPT = "restore-drill.json"         # T-3541: the external drill's receipt, next to the copies
DRILL_HISTORY = "restore-drill.jsonl"
DRILL_SCHEMA = "mm.external_restore_drill.v1"
DRILL_SCRATCH_MARK = ".mm-restore-drill"     # in each scratch folder this tool made (only those are ever deleted)
DRILL_SPACE_FACTOR = 1.1                     # the scratch disk must hold the restored bytes plus a tenth


def external_copies(target: Path) -> list[Path]:
    """T-3541: the completed copies on the drive (Copy-BackupToDrive.ps1 writes COPIED_FROM last), oldest first."""
    if not target.is_dir():
        return []
    found = [d for d in target.iterdir() if d.is_dir() and not d.name.endswith(".partial")
             and (d / "COPIED_FROM").is_file()]
    return sorted(found, key=lambda d: ((d / "COPIED_FROM").stat().st_mtime, d.name))


def manifest_folders(copy: Path) -> list[Path]:
    """A snapshot copy holds one manifest at its root; an after-close copy one per volume folder."""
    if (copy / "manifest.json").is_file():
        return [copy]
    return sorted(d for d in copy.iterdir() if d.is_dir() and (d / "manifest.json").is_file())


def _market_hold(now: datetime) -> str | None:
    """The one session rule (shared.session): a drill reads a whole backup from the drive, so only off-market."""
    import shared.session
    if shared.session.quiet_since(now) is None:
        return "market hours, the pre-open or a day the calendar does not verify (shared.session)"
    return None


def _read_receipt(target: Path) -> dict:
    try:
        body = json.loads((target / DRILL_RECEIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def _drill_due(target: Path, now: datetime, every_days: float) -> str | None:
    """None when a drill is due, else why not: a PASSED drill less than ``every_days`` ago."""
    last = _read_receipt(target)
    try:
        at = datetime.fromisoformat(str(last.get("at")))
    except ValueError:
        return None
    if last.get("ok") is True and (now - at).total_seconds() < every_days * 86400:
        return f"the last drill passed on {last.get('at')} ({last.get('copy')}); the next one is due after {every_days:g} days"
    return None


def _write_receipt(target: Path, receipt: dict, history: bool = True) -> None:
    tmp = target / (DRILL_RECEIPT + ".tmp")
    tmp.write_text(json.dumps(receipt, indent=1), encoding="utf-8")
    os.replace(tmp, target / DRILL_RECEIPT)
    if not history:   # a progress write of a drill still running (one history line per run, at its end)
        return
    with (target / DRILL_HISTORY).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(receipt) + "\n")


def _unfinished(target: Path, last: dict) -> tuple[list[Path], dict[tuple[str, str], dict]]:
    """T-3789 (19 Nov 2026): the copies and the already verified parts of a drill that was paused (the market-hours
    hold, its time budget, or stopped while a part was restored), when every one of those copies is still a completed
    copy on the drive; else nothing (the drill starts again with the newest copies)."""
    cont = last.get("continues") if last.get("ok") is None else None
    if not isinstance(cont, dict):
        return [], {}
    copies = [target / str(name) for name in cont.get("copies") or []]
    if not copies or not all((c / "COPIED_FROM").is_file() for c in copies):
        return [], {}
    return copies, {(str(d.get("copy")), str(d.get("part") or "")): d
                    for d in cont.get("done") or [] if isinstance(d, dict)}


def drill_check(target: Path, now: datetime, *, every_days: float = 7.0) -> dict:
    """T-3809 review (17 Nov 2026): whether `external_drill` would restore now, by its own rules, without restoring:
    {"due": True} or {"ok": None, "skipped": why} (not due, the drive not connected). The market hold is the caller's
    (the nightly script asks it before every step); the drill itself still checks it."""
    why = _drill_due(target, now, every_days)
    if why:
        return {"ok": None, "skipped": why}
    if not target.is_dir():
        return {"ok": None, "skipped": f"{target} is not connected"}
    return {"due": True}


def external_drill(target: Path, now: datetime, *, scratch_root: Path | None = None, every_days: float = 7.0,
                   force: bool = False, held=None, clock=time.monotonic, budget_seconds: float | None = None) -> dict:
    """T-3541: restore the newest completed copy on the external drive into a new scratch folder and verify it (module
    doc). Returns the receipt (written to ``target``), or {"ok": None, "skipped": why} when it did not run.

    T-3789 (19 Nov 2026; root cause of "the restore check has not succeeded"): a whole drill needs about 3 h and runs
    last in the 04:30 task, behind a snapshot of over 2 h, so a weekday night leaves it 90-115 min: on 17 Nov it ran
    into the pre-open and a restore that had verified the snapshot and 3 of 9 volumes was written down as FAILED, and
    from 18 Nov it was not started at all. A drill is now done in parts over the nights it needs: every manifest folder
    that restored and verified is recorded at once (``continues`` in the receipt); a stop for the market, for its time
    (``budget_seconds``) or by the caller's limit leaves the receipt "in progress" (ok None), never failed; the next
    run restores only the remaining parts of the SAME copies while they are still on the drive (else it starts again
    with the newest) and passes only when every part of every kind passed. A real fault fails it as before."""
    held = held or _market_hold
    why = held(now)
    if why:
        return {"ok": None, "skipped": f"not run: {why}"}
    if not force:
        why = _drill_due(target, now, every_days)
        if why:
            return {"ok": None, "skipped": why}
    if not target.is_dir():
        return {"ok": None, "skipped": f"{target} is not connected"}
    started = clock()
    receipt: dict = {"schema": DRILL_SCHEMA, "at": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
                     "copy": None, "ok": False, "problems": [], "manifests": 0, "files": 0, "databases": 0, "rows": 0,
                     "scratch": None, "scratch_kept": False, "copies": []}
    problems: list[str] = receipt["problems"]
    newest = newest_copy_per_kind(external_copies(target))
    resumed, carried = _unfinished(target, _read_receipt(target))
    if resumed:
        newest = resumed
    done: list[dict] = []
    if not newest:
        problems.append(f"no completed copy (COPIED_FROM) under {target}")
        _write_receipt(target, receipt)
        return receipt
    receipt["copy"] = ", ".join(c.name for c in newest)
    root = Path(scratch_root) if scratch_root is not None else target
    # its scratch is on the external drive (no live data there; the room check below): the D: floor does not apply
    floor = 0.0 if scratch_root is None or Path(root).anchor.lower() == Path(target).anchor.lower() else None
    plans = []
    for copy in newest:   # the expected files of each kind: every manifest finished and listing files
        found, label_problems = _copy_manifests(copy)
        problems.extend(label_problems)
        plans.append((copy, found))
        receipt["manifests"] += len(found)
    scratch = root / f"restore-drill-{now.astimezone(timezone.utc):%Y%m%d-%H%M%S}"
    resolved = scratch.resolve()
    if any(resolved == c.resolve() or c.resolve() in resolved.parents for c in newest):
        problems.append("the scratch folder would be inside the copy: refused")
    largest = max((_restored_bytes(found) for _c, found in plans), default=0)
    try:
        free = shutil.disk_usage(root if root.exists() else _first_existing(root)).free
    except OSError:
        free = None
    if free is not None and free < largest * DRILL_SPACE_FACTOR:
        problems.append(f"not enough space on the scratch disk: {free / 2**30:.1f} GB free, "
                        f"{largest * DRILL_SPACE_FACTOR / 2**30:.1f} GB needed")
    if problems:
        receipt["restore_seconds"] = round(clock() - started, 1)
        _write_receipt(target, receipt)
        return receipt
    if root.is_dir():
        for old in root.glob("restore-drill-*"):   # an earlier failed drill's kept scratch (made by this tool only)
            if old.is_dir() and (old / DRILL_SCRATCH_MARK).exists():
                shutil.rmtree(old, ignore_errors=True)
    scratch.mkdir(parents=True)
    (scratch / DRILL_SCRATCH_MARK).write_text(receipt["copy"], encoding="utf-8")
    receipt["scratch"] = str(scratch)
    total = sum(len(found) for _copy, found in plans)

    def in_progress(why: str) -> dict:
        """The receipt of a drill that is not finished and has found no fault: the verified parts, to be continued."""
        return {"schema": DRILL_SCHEMA, "at": receipt["at"], "copy": receipt["copy"], "ok": None,
                "skipped": f"in progress: {len(done)} of {total} parts restored and verified; {why}; the next run "
                           "continues with the same copies",
                "continues": {"copies": [c.name for c in newest], "done": list(done)}}
    paused = ""
    for copy, found in plans:
        part = {"kind": copy_kind(copy.name), "copy": copy.name, "ok": False, "files": 0, "databases": 0, "rows": 0,
                "problems": []}
        receipt["copies"].append(part)
        kind_started = clock()
        restored = scratch / "restored" / copy.name if len(plans) > 1 else scratch / "restored"
        for folder, rel, _body in found:
            earlier = carried.get((copy.name, rel))
            if earlier:   # restored and verified in an earlier run of this same drill
                for key in ("files", "databases", "rows"):
                    part[key] += int(earlier.get(key) or 0)
                done.append(earlier)
                continue
            why = held(now + timedelta(seconds=clock() - started))   # the market may open while it runs
            if not why and budget_seconds is not None and clock() - started >= budget_seconds:
                why = "the time this run had before the market-hours hold was used"
            if why:
                paused = f"stopped before {rel or copy.name}: {why}"
                break
            result = drill(folder, restored / rel if rel else restored, clock=clock, floor_gb=floor)
            for key in ("files", "databases", "rows"):
                part[key] += result.get(key, 0)
            part["problems"].extend(f"{rel + ': ' if rel else ''}{p}" for p in result.get("problems", []))
            if not result.get("problems"):
                done.append({"copy": copy.name, "part": rel, **{k: result.get(k, 0) for k in ("files", "databases", "rows")}})
                if not problems and not part["problems"] and len(done) < total:
                    # kept at once: a run ended by its caller's limit while the next part restores loses only that part
                    _write_receipt(target, in_progress("stopped while the next part was restored"), history=False)
        part["ok"] = not part["problems"] and not paused
        part["restore_seconds"] = round(clock() - kind_started, 1)
        for key in ("files", "databases", "rows"):
            receipt[key] += part[key]
        prefix = f"{copy.name}: " if len(plans) > 1 else ""
        problems.extend(prefix + p for p in part["problems"])
        del part["problems"][20:]
        if part["ok"] and len(plans) > 1:
            shutil.rmtree(restored, ignore_errors=True)   # room for the next kind: only the largest needs to fit
        if paused:
            break
    if paused and not problems:   # no fault found so far: paused, never failed (17 Nov: a market stop read as FAILED)
        shutil.rmtree(scratch, ignore_errors=True)   # every part in it verified
        waiting = in_progress(paused)
        _write_receipt(target, waiting)
        return waiting
    if paused:
        problems.append(paused)
    receipt["ok"] = not problems and len(receipt["copies"]) == len(plans)
    del problems[20:]
    if receipt["ok"]:
        shutil.rmtree(scratch, ignore_errors=True)
    else:
        receipt["scratch_kept"] = True
    receipt["restore_seconds"] = round(clock() - started, 1)
    _write_receipt(target, receipt)
    return receipt


def copy_kind(name: str) -> str:
    """The backup kind of a copy on the drive from its name (<PC>-<kind>-<name>, Copy-BackupToDrive.ps1)."""
    match = re.search(r"-(snapshot|volume-backup)-", name)
    return match.group(1) if match else "other"


def newest_copy_per_kind(copies: list[Path]) -> list[Path]:
    """The newest completed copy of each kind (``copies`` oldest first), in kind order: snapshot, volume-backup, other."""
    newest: dict[str, Path] = {}
    for copy in copies:
        newest[copy_kind(copy.name)] = copy
    return [newest[k] for k in ("snapshot", "volume-backup", "other") if k in newest]


def _copy_manifests(copy: Path) -> tuple[list[tuple[Path, str, dict]], list[str]]:
    folders = manifest_folders(copy)
    found, problems = [], []
    for folder in folders:
        rel = "" if folder == copy else folder.relative_to(copy).as_posix()
        label = rel or copy.name
        if not (folder / "COMPLETE").exists():
            problems.append(f"{label}: no COMPLETE marker")
            continue
        try:
            body = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            problems.append(f"{label}: manifest.json unreadable")
            continue
        if not body.get("files"):
            problems.append(f"{label}: the manifest lists no files")
            continue
        found.append((folder, rel, body))
    if not folders:
        problems.append(f"{copy.name}: no manifest.json")
    return found, problems


def _restored_bytes(found: list[tuple[Path, str, dict]]) -> int:
    return sum(e.get("raw_bytes", e.get("bytes", 0)) for _f, _r, m in found for e in m["files"])


def _first_existing(path: Path) -> Path:
    while not path.exists() and path.parent != path:
        path = path.parent
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("--source", required=True)
    s.add_argument("--dest", required=True)
    s.add_argument("--include-secrets", action="store_true")
    s.add_argument("--volume", default="", help="T-1558: the source is this one volume (key), not the whole data root")
    s.add_argument("--base", default="", help="T-3028: a previous verified copy: unchanged files are hard-linked to it")
    s.add_argument("--compress", action="store_true", help="T-3028: store databases and text files gzip-compressed")
    v = sub.add_parser("verify")
    v.add_argument("--backup", required=True)
    d = sub.add_parser("drill")
    d.add_argument("--backup", required=True)
    d.add_argument("--scratch", default="", help="a new, empty folder; default: MarketMind-restore/<backup name> on "
                                                 "the external backup drive when it is attached (owner 16 Nov 2026)")
    d.add_argument("--mark-ok", action="store_true",
                   help="16 Nov 2026: after a PASSED drill write DRILL_OK (the result) into the backup and delete the "
                        "restored copy, as Run-Docker.ps1 does after the nightly snapshot; a failed one keeps it")
    x = sub.add_parser("external-drill", help="T-3541: restore drill of the newest copy on the external drive")
    x.add_argument("--target", required=True)
    x.add_argument("--scratch-root", default="", help="where the scratch folder is made (default: the target drive)")
    x.add_argument("--every-days", type=float, default=7.0)
    x.add_argument("--force", action="store_true", help="run even when the last passed drill is recent")
    x.add_argument("--budget-minutes", type=float, default=0.0,
                   help="T-3789: start no further part after this many minutes (the time left before the market-hours "
                        "hold); the verified parts are kept and the next run continues")
    x.add_argument("--check", action="store_true",
                   help="T-3809 review: only say whether a drill is due ({due: true} or the skip), restore nothing")
    args = ap.parse_args(argv)
    if args.cmd == "external-drill" and args.check:
        print(json.dumps(drill_check(Path(args.target), datetime.now(timezone.utc), every_days=args.every_days)))
        return 0
    if args.cmd == "external-drill":
        result = external_drill(Path(args.target), datetime.now(timezone.utc),
                                scratch_root=Path(args.scratch_root) if args.scratch_root else None,
                                every_days=args.every_days, force=args.force,
                                budget_seconds=args.budget_minutes * 60 if args.budget_minutes > 0 else None)
        print(json.dumps(result))
        return 0 if result["ok"] is not False else 1
    if args.cmd == "snapshot":
        m = snapshot(Path(args.source), Path(args.dest), args.include_secrets, volume=args.volume,
                     base=Path(args.base) if args.base else None, compress=args.compress)
        print(json.dumps({"snapshot": args.dest, "files": len(m["files"]), "databases": m["databases"],
                          "bytes": m["bytes"], "seconds": m["seconds"], "includes_secrets": m["includes_secrets"],
                          "base": m["base"], "reused_files": m["reused_files"], "linked_files": m["linked_files"],
                          "link_fallbacks": m["link_fallbacks"], "written_bytes": m["written_bytes"],
                          "raw_bytes": m["raw_bytes"]}))
        return 0
    if args.cmd == "verify":
        result = verify(Path(args.backup))
    else:
        scratch = Path(args.scratch) if args.scratch else None
        if scratch is None:
            root = external_restore_root()
            if root is None:
                ap.error("the external backup drive is not attached: say where to restore with --scratch <new folder>")
            scratch = root / Path(args.backup).name
        result = drill(Path(args.backup), scratch)
        if args.mark_ok and result.get("ok"):
            (Path(args.backup) / "DRILL_OK").write_text(json.dumps(result), encoding="utf-8")
            shutil.rmtree(scratch, ignore_errors=True)   # the drill's own restored copy (it only restores into a new folder)
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
