#!/usr/bin/env python3
"""T-946 (owner 22 Oct 2026: "move live data to Docker volumes tonight with a consistent copy, an hourly safety copy and
an after-close copy to D:"): the container-side copy tool for the Docker named volumes. Standard library only, so it
runs in any MarketMind Python image (the host scripts run it in a throwaway `docker run --rm` of the ideas image,
from the committed copy of this file: `git show <sha>:deploy/docker/volume_copy.py`).

    python volume_copy.py migrate --src /src --dest /dest [--exclude GLOB]... [--owner 10001:10001]
                                  [--force-recopy] [--dry-run]
    python volume_copy.py safety  --root /v --dest /safety [--keep 3] [--since EPOCH] [--db-exclude GLOB]...
                                  [--live GLOB]...

migrate: one-time copy of a stopped service's D: folder into its (empty) named volume. SQLite files go through the
  SQLite online backup API from a read-only source connection (never a raw copy of a WAL database); every other file is
  copied with its times. Then the target is verified against the source: PRAGMA integrity_check on both sides, per-table
  row counts equal, the same file list and sizes. A target that already holds data is refused (exit 3) unless
  --force-recopy, which empties the TARGET VOLUME only (the D: source is never written: it is mounted read-only).
  --dry-run reports what would be copied and the target's state, and writes nothing.
safety: the hourly in-session safety copy from the live volumes (mounted read-only) into the mm-safety volume, at the
  lowest CPU and I/O priority. Every SQLite database (minus --db-exclude) through the backup API in ONE step: under WAL a
  reader never blocks the writers, and a stepwise copy restarts from page 1 whenever a service commits between steps
  (sqlite3_backup_step; T-814 hit that on the nightly snapshot), so "small pages + sleep" would never finish on these
  databases. Live append-only files (quote tapes, session logs, today's bars) changed since --since are copied
  append-safe: the bytes present when the copy starts, cut back to the last complete line for line-based formats.
  Writes <dest>/<YYYYMMDD-HHMM>/<volume>/..., report.json and COMPLETE last; every run (ok or failed)
  keeps the newest --keep complete copies and removes the older and the failed ones (prune: report.json removed).
  A database is never read immutable here (T-2441): one that cannot be opened read-only with locks (a WAL database
  with no -wal/-shm: no service holds it open) is byte-copied only when provably unchanged during the copy
  (stable_copy; report.json stable_copies), otherwise SKIPPED with its reason in report.json (skipped_databases,
  problems) and the run is not ok. Only migrate (stack stopped) may read immutable.
  19 Nov 2026: such a database is tried again after the others (SAFETY_RETRY_ROUNDS rounds, SAFETY_RETRY_PAUSE_S apart);
  one still in use then makes the run WAITING (report.json waiting, exit 4: no COMPLETE, nothing torn, the next hourly
  run copies it), never a failure; any other problem is still a failure (exit 1).

Secrets are never copied (the snapshot tool's name patterns: Kite env files, session.env, tokens, keys). Exit codes:
0 ok, 1 verification failed, 2 usage/IO error, 3 refused (target not empty), 4 waiting (safety: a database in use).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# the same names as core/data_backup/snapshot.py (this file runs stand-alone from `git show`, so it holds its own copy;
# tests/ops/test_t1449_backup_wiring.py keeps the two equal).
SECRET_PATTERNS = (".env", ".env.*", "*.env", "session.env", "*.key", "*.pem", "client-token", "session_token",
                   "service-token", "telemetry-token", ".kite-env-*", ".kite-session-*")
SIDE_FILES = ("-wal", "-shm", "-journal")
SQLITE_HEADER = b"SQLite format 3\x00"
BUSY_MS = 30_000
LINE_FORMATS = (".jsonl", ".ndjson", ".csv", ".log", ".txt")
# 19 Nov 2026: a database a service had open (or was writing) at the instant of the copy is tried again this often, this
# long after the others are done, before the run says it is waiting for it (the next hourly run copies it)
SAFETY_RETRY_ROUNDS = 3
SAFETY_RETRY_PAUSE_S = 20.0
STAGE = ".t946-stage"   # migration staging folder on the target (removed after the verification)
STAMP_RE = re.compile(r"^\d{8}-\d{4}$")
IST = timezone(timedelta(hours=5, minutes=30))
# safety defaults: the operational log database is 780 MB of request telemetry (rebuilt from nothing a trader needs;
# kept by the after-close copy and the nightly snapshot); backups/ folders hold the services' own pre-migration copies
DEFAULT_DB_EXCLUDE = ("orchestrator-observability.sqlite3", "*/backups/*", "backups/*")
DEFAULT_LIVE = ("replay-data/live_sessions/*", "replay-data/market_minds/ticks/*", "replay-data/market_minds/bars_1m/*",
                "replay-data/market_minds/spool/*")


def is_secret(name: str) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in SECRET_PATTERNS)


def excluded(rel: str, patterns) -> bool:
    return any(fnmatch.fnmatch(rel, p) or rel == p for p in patterns)


def is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(16) == SQLITE_HEADER
    except OSError:
        return False


def walk(root: Path, exclude=()) -> tuple[list[str], list[str]]:
    """(files, skipped) relative posix paths under root. Directories matching an exclude are pruned; -wal/-shm/-journal
    side files (their content is in the backup) and secrets are never listed as files."""
    files, skipped = [], []
    for dirpath, dirs, names in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        keep = []
        for d in sorted(dirs):
            if excluded(rel_dir + d, exclude):
                skipped.append(rel_dir + d + "/")
            else:
                keep.append(d)
        dirs[:] = keep
        for name in sorted(names):
            rel = rel_dir + name
            if name.endswith(SIDE_FILES):
                continue
            if is_secret(name) or excluded(rel, exclude):
                skipped.append(rel)
                continue
            files.append(rel)
    return files, skipped


class NotReadableLive(sqlite3.OperationalError):
    """T-2441: a database the in-session safety copy could not open read-only with locks (no -wal/-shm to read it
    through on the read-only mount). The run reports it SKIPPED with this reason; it is never read immutable."""


def _ro(path: Path, offline: bool = False) -> sqlite3.Connection:
    """Read-only connection. On a read-only mount SQLite reads a WAL database through its existing -shm (a service
    holds it open). A database with no -wal/-shm cannot get a new -shm on a read-only mount and the normal open fails.
    offline (migrate: the stack is stopped, nothing can write): its main file is then complete and it is opened
    immutable. In session (safety, offline False) it is NEVER opened immutable: immutable reads the main file with no
    locks while a service may be checkpointing into it, which gave the torn copy of snapshots.db on 30 Oct 12:00 IST
    ("invalid page number", T-2441); NotReadableLive is raised instead. A -wal without a -shm is never opened immutable
    (that would drop the WAL's commits): the open fails and is reported."""
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=BUSY_MS / 1000)
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.OperationalError as exc:
        if Path(str(path) + "-wal").exists() or Path(str(path) + "-shm").exists():
            raise
        if not offline:
            raise NotReadableLive(f"no read-only open with locks while the services run ({exc}); "
                                  "never read immutable in session") from exc
        conn = sqlite3.connect(uri + "&immutable=1", uri=True, timeout=BUSY_MS / 1000)
    conn.execute(f"PRAGMA busy_timeout = {BUSY_MS}")
    return conn


def db_facts(path: Path, offline: bool = False) -> dict:
    conn = _ro(path, offline)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        rows = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    return {"integrity": integrity, "rows": rows, "journal_mode": mode}


def backup_sqlite(src: Path, dst: Path, keep_wal: bool, offline: bool = False) -> None:
    """Consistent copy through the online backup API, ONE step (see the module note); source read-only (offline: _ro)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    source = _ro(src, offline)
    target = sqlite3.connect(dst)
    try:
        wal = source.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        source.backup(target, pages=-1)
        # a migrated database keeps WAL (the services expect it); a safety copy is one self-contained file
        target.execute("PRAGMA journal_mode = " + ("WAL" if wal and keep_wal else "DELETE"))
    finally:
        target.close()
        source.close()


def _side_files(path: Path) -> bool:
    return any(Path(str(path) + suffix).exists() for suffix in SIDE_FILES)


def _fingerprint(path: Path) -> tuple[int, int]:
    st = path.stat()
    return st.st_size, st.st_mtime_ns


def stable_copy(src: Path, stage: Path, tries: int = 3) -> Path | None:
    """T-2441 follow-up (2-4 Nov 2026: every hourly safety copy of all three session days failed on the same three
    databases, aiad.sqlite3, news.sqlite3 and instrument_master.sqlite3: WAL databases whose service had no connection
    open, so no -wal/-shm existed and the read-only mount could not take a lock). Their main file is then complete and
    nothing is writing it: a writer first creates the -wal (or -journal), and only a checkpoint from that -wal writes the
    main file. The bytes are copied into a staging file and kept ONLY when no side file existed before or after and the
    main file's size and modification time did not change during the copy; otherwise tried again, and None after
    `tries` (the caller SKIPS it as before). Never an immutable read of the live file; the staged copy is checked by
    PRAGMA integrity_check after its backup."""
    for _ in range(max(1, tries)):
        if _side_files(src):
            return None
        before = _fingerprint(src)
        stage.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, stage)
        if not _side_files(src) and _fingerprint(src) == before and stage.stat().st_size == before[0]:
            return stage
    stage.unlink(missing_ok=True)
    return None


def backup_staged(stage: Path, dst: Path) -> None:
    """The safety copy's one self-contained file from a stable staged copy (stable_copy), then the stage is removed."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(stage)
    target = sqlite3.connect(dst)
    try:
        source.backup(target, pages=-1)
        target.execute("PRAGMA journal_mode = DELETE")
    finally:
        target.close()
        source.close()
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(stage) + suffix).unlink(missing_ok=True)


def copy_append_safe(src: Path, dst: Path) -> int:
    """The bytes present now; line formats are cut back to the last full line (a writer may be mid-line)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    size = src.stat().st_size
    with src.open("rb") as fh:
        data = fh.read(size)
    if src.suffix in LINE_FORMATS and data and not data.endswith(b"\n"):
        data = data[: data.rfind(b"\n") + 1]
    dst.write_bytes(data)
    st = src.stat()
    os.utime(dst, (st.st_atime, st.st_mtime))
    return len(data)


def stage_quiescent(s: Path, stage: Path) -> Path:
    """Migration fallback when a stopped service's database cannot be opened read-only where it is (a -wal left without
    a usable -shm): the stack is stopped, so the database and its -wal/-shm are quiescent and are copied byte for byte
    into a staging folder on the target, opened there (WAL recovery may write) and backed up from there."""
    stage.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        side = Path(str(s) + suffix)
        if side.exists():
            shutil.copy2(side, Path(str(stage) + suffix))
    return stage


def copy_tree(src: Path, dst: Path, exclude=(), keep_wal: bool = True, stage_root: Path | None = None) -> list[dict]:
    """Copy src into dst. Returns entries; a database read through a staging copy has "read_from" (verify uses it)."""
    files, _ = walk(src, exclude)
    entries = []
    for rel in files:
        s, d = src / rel, dst / rel
        if is_sqlite(s):
            try:
                backup_sqlite(s, d, keep_wal, offline=True)    # migrate only: the stack is stopped
                entries.append({"path": rel, "kind": "sqlite"})
            except sqlite3.OperationalError:
                if stage_root is None:
                    raise
                staged = stage_quiescent(s, stage_root / rel)
                backup_sqlite(staged, d, keep_wal, offline=True)
                entries.append({"path": rel, "kind": "sqlite", "read_from": str(staged)})
        else:
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
            entries.append({"path": rel, "kind": "file", "bytes": d.stat().st_size})
    for dirpath, dirs, _names in os.walk(src):   # empty folders the services expect (logs/, session/...)
        rel_dir = Path(dirpath).relative_to(src).as_posix()
        for d in list(dirs):
            rel = d if rel_dir == "." else f"{rel_dir}/{d}"
            if excluded(rel, exclude):
                dirs.remove(d)
            else:
                (dst / rel).mkdir(parents=True, exist_ok=True)
    return entries


def verify_tree(src: Path, dst: Path, exclude=(), read_from: dict | None = None) -> dict:
    """Source vs target: same file list, same sizes for plain files, integrity ok and equal row counts per table for
    every SQLite file. read_from: rel -> the byte-identical staging copy to read a source database from."""
    read_from = read_from or {}
    src_files, skipped = walk(src, exclude)
    dst_files, _ = walk(dst, (STAGE + "/*", STAGE))
    problems, databases, rows = [], 0, 0
    missing = sorted(set(src_files) - set(dst_files))
    extra = sorted(set(dst_files) - set(src_files))
    problems += [f"{p}: missing in the target" for p in missing]
    problems += [f"{p}: in the target but not in the source" for p in extra]
    total_bytes = 0
    for rel in sorted(set(src_files) & set(dst_files)):
        s, d = src / rel, dst / rel
        if is_sqlite(s):
            databases += 1
            a, b = db_facts(Path(read_from.get(rel, s)), offline=True), db_facts(d, offline=True)   # migrate: stopped
            if a["integrity"] != "ok":
                problems.append(f"{rel}: SOURCE integrity_check said {a['integrity']!r}")
            if b["integrity"] != "ok":
                problems.append(f"{rel}: target integrity_check said {b['integrity']!r}")
            if a["rows"] != b["rows"]:
                diff = {t: [a["rows"].get(t), b["rows"].get(t)] for t in set(a["rows"]) | set(b["rows"])
                        if a["rows"].get(t) != b["rows"].get(t)}
                problems.append(f"{rel}: row counts differ (table: [source, target]) {diff}")
            rows += sum(b["rows"].values())
        else:
            if s.stat().st_size != d.stat().st_size:
                problems.append(f"{rel}: size {s.stat().st_size} vs {d.stat().st_size}")
            total_bytes += d.stat().st_size
    return {"ok": not problems, "problems": problems, "files": len(src_files), "databases": databases, "rows": rows,
            "plain_bytes": total_bytes, "left_on_source": skipped}


def entries_of(path: Path) -> list[str]:
    try:
        return sorted(os.listdir(path))
    except FileNotFoundError:
        return []


def clear_dir(path: Path) -> None:
    """--force-recopy: empty the TARGET volume's mount point (never the mount point itself)."""
    for name in entries_of(path):
        p = path / name
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()


def chown_tree(path: Path, uid: int, gid: int) -> None:
    os.chown(path, uid, gid)
    for dirpath, dirs, names in os.walk(path):
        for n in dirs + names:
            os.lchown(os.path.join(dirpath, n), uid, gid)


def plan(src: Path, exclude=()) -> dict:
    files, skipped = walk(src, exclude)
    dbs = [f for f in files if is_sqlite(src / f)]
    size = sum((src / f).stat().st_size for f in files)
    return {"files": len(files), "databases": dbs, "bytes": size, "left_on_source": skipped}


def migrate(src: Path, dest: Path, exclude=(), owner: str = "10001:10001", force_recopy: bool = False,
            dry_run: bool = False) -> tuple[int, dict]:
    if not src.is_dir():
        return 2, {"ok": False, "error": f"source {src} is not a folder"}
    present = entries_of(dest)
    report = {"source": str(src), "target": str(dest), "target_entries_before": len(present), "plan": plan(src, exclude)}
    if present and not force_recopy:
        report.update(ok=False, refused=f"target already holds {len(present)} entries ({', '.join(present[:5])}): "
                      "nothing was copied; rerun with -ForceRecopy only to replace the volume's content")
        return 3, report
    if dry_run:
        report.update(ok=True, dry_run=True, would=("empty the target, then copy" if present else "copy") +
                      f" {report['plan']['files']} files ({len(report['plan']['databases'])} SQLite via the backup API)")
        return 0, report
    started = time.monotonic()
    if present:
        clear_dir(dest)
    entries = copy_tree(src, dest, exclude, keep_wal=True, stage_root=dest / STAGE)
    read_from = {e["path"]: e["read_from"] for e in entries if e.get("read_from")}
    report["verify"] = verify_tree(src, dest, exclude, read_from)
    report["staged"] = sorted(read_from)
    if (dest / STAGE).exists():
        shutil.rmtree(dest / STAGE)
    uid, gid = (int(x) for x in owner.split(":"))
    chown_tree(dest, uid, gid)
    report["seconds"] = round(time.monotonic() - started, 1)
    report["ok"] = report["verify"]["ok"]
    return (0 if report["ok"] else 1), report


def low_priority() -> None:
    """Lowest CPU and idle I/O class for this process, so the live services always win (best effort)."""
    try:
        os.nice(19)
    except OSError:
        pass
    try:
        subprocess.run(["ionice", "-c", "3", "-p", str(os.getpid())], check=False, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def ist_midnight_epoch(now: datetime | None = None) -> float:
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


IN_PROGRESS_MINUTES = 60   # a folder with no report.json younger than this may still be written by another run


def _stamp_time(stamp: str) -> datetime | None:
    try:
        return datetime.strptime(stamp, "%Y%m%d-%H%M").replace(tzinfo=IST)
    except ValueError:
        return None   # named like a stamp but no real time (20261399-9999): never "in progress"


def prune(dest: Path, keep: int, current: str | None = None, now: datetime | None = None) -> list[str]:
    """Retention of the safety volume, run by EVERY safety run (ok or failed). Keeps: the newest `keep` COMPLETE copies,
    the newest failed copy when it is newer than all of them (its report.json says why it failed; its databases are the
    freshest there are), and a copy still being written (`current`, or no report.json yet and its stamp less than
    IN_PROGRESS_MINUTES old). Every other stamped folder is removed, oldest first, and returned. Only folders named like
    a stamp are ever touched.
    T-2441 (4 Nov 2026): the earlier rule skipped every incomplete folder newer than the newest complete one as "still
    being written", so after the last COMPLETE copy (30 Oct 15:00) each failed hourly copy of 2-4 Nov stayed: 24 folders,
    59 GB, where the rule said 3."""
    now = now or datetime.now(timezone.utc)
    stamps = sorted(p.name for p in dest.iterdir() if p.is_dir() and STAMP_RE.match(p.name))
    complete = [s for s in stamps if (dest / s / "COMPLETE").exists()]
    keep_set = set(complete[-keep:]) if keep > 0 else set()
    failed = [s for s in stamps if s not in complete and (dest / s / "report.json").exists()]
    if failed and (not complete or failed[-1] > complete[-1]):
        keep_set.add(failed[-1])
    for s in stamps:
        if s in complete or (dest / s / "report.json").exists():
            continue
        started = _stamp_time(s)
        if s == current or (started is not None and now - started < timedelta(minutes=IN_PROGRESS_MINUTES)):
            keep_set.add(s)   # the copy in progress (this run's or another run's)
    removed = []
    for s in stamps:
        if s not in keep_set:
            shutil.rmtree(dest / s)
            removed.append(s)
    return removed


def cache_skips() -> frozenset[str]:
    """T-1558: the refetchable caches (<volume>/<path>) the nightly snapshot leaves out, from the one reading of the
    storage registry (core/data_backup/snapshot.py SKIPPED_FILES). The safety copy runs in a MarketMind image
    (PYTHONPATH /opt/core), so that module is importable there; outside an image, add core/ to sys.path."""
    from data_backup.snapshot import SKIPPED_FILES
    return frozenset(SKIPPED_FILES)


def safety(root: Path, dest: Path, keep: int = 3, since: float | None = None, db_exclude=DEFAULT_DB_EXCLUDE,
           live=DEFAULT_LIVE, now: datetime | None = None, skip_files=frozenset(),
           retry_rounds: int = SAFETY_RETRY_ROUNDS, retry_pause: float = SAFETY_RETRY_PAUSE_S,
           sleep=time.sleep) -> tuple[int, dict]:
    now = now or datetime.now(timezone.utc)
    since = ist_midnight_epoch(now) if since is None else since
    stamp = now.astimezone(IST).strftime("%Y%m%d-%H%M")
    out = dest / stamp
    if out.exists():
        return 3, {"ok": False, "refused": f"{out} exists (a safety copy runs at most once a minute)",
                   "removed": prune(dest, keep, current=stamp, now=now)}
    out.mkdir(parents=True)
    started = time.monotonic()
    report = {"stamp": stamp, "since": since, "volumes": {}, "problems": [], "skipped_caches": sorted(skip_files),
              "skipped_databases": []}
    try:
        _safety_copy(root, out, report, since, db_exclude, live, skip_files, retry_rounds, retry_pause, sleep)
    except (OSError, sqlite3.Error, ValueError) as exc:
        report["problems"].append(f"the copy stopped: {type(exc).__name__}: {exc}")
    # a database still in use after the retries is WAITING (the next hourly run copies it), unless something else failed
    report["waiting"] = None
    if report["skipped_databases"] and not report["problems"]:
        names = ", ".join(d["path"] for d in report["skipped_databases"])
        report["waiting"] = (f"{names} was in use by a service each time the copy tried; it is copied again at the "
                             "next hourly run")
    elif report["skipped_databases"]:
        report["problems"].extend(f"{d['path']}: SKIPPED: {d['reason']}" for d in report["skipped_databases"])
    try:
        shutil.rmtree(out / STAGE, ignore_errors=True)
        report["seconds"] = round(time.monotonic() - started, 1)
        report["ok"] = not report["problems"] and not report["waiting"]
        (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        if report["ok"]:
            (out / "COMPLETE").write_text(stamp, encoding="utf-8")
    except OSError as exc:   # a full disk: the copy failed, the retention below still runs
        report["problems"].append(f"the copy could not be finished: {type(exc).__name__}: {exc}")
        report["ok"] = False
    # T-2441: retention on EVERY run, ok or failed (failed copies kept piling up while no copy completed)
    report["removed"] = prune(dest, keep, current=stamp, now=now)
    return (0 if report["ok"] else 4 if report["waiting"] else 1), report


def _database_facts(done: dict, rel: str, d: Path, full: str, report: dict) -> None:
    facts = db_facts(d)
    if facts["integrity"] != "ok":
        report["problems"].append(f"{full}: integrity of the copy {facts['integrity']!r}")
    done["databases"].append({"path": rel, "rows": sum(facts["rows"].values()), "bytes": d.stat().st_size})


def _retry_busy(busy: list[dict], out: Path, report: dict, rounds: int, pause: float, sleep) -> None:
    """A database the first pass could not copy (in use, or changing while its bytes were copied) is tried again after
    the others, up to `rounds` times `pause` seconds apart; what is still in use after that is reported SKIPPED."""
    for _ in range(max(0, rounds)):
        if not busy:
            return
        sleep(pause)
        for item in list(busy):
            s, d, full = item["src"], item["dst"], item["full"]
            try:
                try:
                    backup_sqlite(s, d, keep_wal=False)
                except NotReadableLive:
                    staged = stable_copy(s, out / STAGE / full)
                    if staged is None:
                        continue
                    backup_staged(staged, d)
                    report.setdefault("stable_copies", []).append(full)
                _database_facts(item["done"], item["rel"], d, full, report)
                busy.remove(item)
            except (OSError, sqlite3.Error) as exc:
                if isinstance(exc, sqlite3.OperationalError) and not isinstance(exc, NotReadableLive):
                    item["reason"] = f"{item['reason']}; then {exc}"   # a lock held at that moment: busy, tried again
                    continue
                report["problems"].append(f"{full}: {type(exc).__name__}: {exc}")
                busy.remove(item)


def _safety_copy(root: Path, out: Path, report: dict, since: float, db_exclude, live, skip_files,
                 retry_rounds: int = SAFETY_RETRY_ROUNDS, retry_pause: float = SAFETY_RETRY_PAUSE_S,
                 sleep=time.sleep) -> None:
    busy: list[dict] = []
    for vol in sorted(p for p in root.iterdir() if p.is_dir()):
        files, _ = walk(vol)
        done = {"databases": [], "live_files": 0, "live_bytes": 0}
        for rel in files:
            full = f"{vol.name}/{rel}"
            s = vol / rel
            if full in skip_files:
                continue
            try:
                if is_sqlite(s):
                    if excluded(full, db_exclude) or excluded(rel, db_exclude):
                        continue
                    d = out / vol.name / rel
                    try:
                        backup_sqlite(s, d, keep_wal=False)    # in session: never immutable (T-2441)
                    except NotReadableLive as exc:
                        staged = stable_copy(s, out / STAGE / vol.name / rel)
                        if staged is None:
                            # tried again after the others; still in use then: SKIPPED, said in the result, the run
                            # waiting (no COMPLETE): never a torn copy, never ok
                            busy.append({"src": s, "dst": d, "full": full, "rel": rel, "done": done,
                                         "reason": f"{exc}; and it changed during a byte copy"})
                            continue
                        backup_staged(staged, d)
                        report.setdefault("stable_copies", []).append(full)
                    _database_facts(done, rel, d, full, report)
                elif excluded(full, live) and s.stat().st_mtime >= since and not rel.endswith(".lock"):
                    done["live_bytes"] += copy_append_safe(s, out / vol.name / rel)
                    done["live_files"] += 1
            except (OSError, sqlite3.Error) as exc:
                report["problems"].append(f"{full}: {type(exc).__name__}: {exc}")
        report["volumes"][vol.name] = done
    _retry_busy(busy, out, report, retry_rounds, retry_pause, sleep)
    for item in busy:
        report["skipped_databases"].append({"path": item["full"], "reason": item["reason"]})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate")
    m.add_argument("--src", required=True)
    m.add_argument("--dest", required=True)
    m.add_argument("--exclude", action="append", default=[])
    m.add_argument("--owner", default="10001:10001")
    m.add_argument("--force-recopy", action="store_true")
    m.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("safety")
    s.add_argument("--root", required=True)
    s.add_argument("--dest", required=True)
    s.add_argument("--keep", type=int, default=3)
    s.add_argument("--since", type=float, default=None)
    s.add_argument("--db-exclude", action="append", default=None)
    s.add_argument("--live", action="append", default=None)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "migrate":
            code, report = migrate(Path(args.src), Path(args.dest), args.exclude, args.owner, args.force_recopy,
                                   args.dry_run)
        else:
            low_priority()
            code, report = safety(Path(args.root), Path(args.dest), args.keep, args.since,
                                  tuple(args.db_exclude) if args.db_exclude else DEFAULT_DB_EXCLUDE,
                                  tuple(args.live) if args.live else DEFAULT_LIVE, skip_files=cache_skips())
    except (OSError, sqlite3.Error, ValueError) as exc:
        code, report = 2, {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    sys.exit(main())
