#!/usr/bin/env python3
"""Reversible migration of checkout-local runtime data to /var/lib/mia.

The migration itself is deliberately opt-in and requires the operator to stop
the MarketMind units first. It never prints the contents of the Kite file.
Run as root after stopping the services:

    python3 scripts/runtime_state.py migrate --services-stopped
    python3 scripts/runtime_state.py rollback <backup-directory> --services-stopped

Tests inject temporary repo/state roots and never touch a running service.
"""
from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    repo: Path
    state: Path

    @property
    def orchestrator_db(self) -> Path:
        return self.repo / "mia/orchestrator/data/orchestrator.sqlite3"

    @property
    def tracker_db(self) -> Path:
        return self.repo / "mia/trade_tracker/data/tracker.sqlite3"

    @property
    def athena_data(self) -> Path:
        return self.repo / "mia/athena/app/ai/data"

    @property
    def kite_source(self) -> Path:
        return self.repo / "mia/athena/app/ai/.env.local"

    @property
    def runtime_env(self) -> Path:
        return self.state / "runtime-state.env"

    def destinations(self) -> dict[str, Path]:
        return {"orchestrator_db": self.state / "orchestrator.sqlite3",
                "tracker_db": self.state / "tracker.sqlite3",
                "athena_data": self.state / "athena-data",
                "kite_env": self.state / "kite.env"}


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def tree_hash(path: Path) -> str:
    digest = hashlib.sha256()
    for child in sorted(p for p in path.rglob("*") if p.is_file()):
        digest.update(child.relative_to(path).as_posix().encode())
        digest.update(bytes.fromhex(file_hash(child)))
    return digest.hexdigest()


def sqlite_content_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30) as db:
        for line in db.iterdump():
            digest.update(line.encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def _sqlite_backup(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
    try:
        src.execute("PRAGMA busy_timeout=30000")
        dst = sqlite3.connect(destination)
        try:
            src.backup(dst)
            result = dst.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            dst.close()
    finally:
        src.close()
    if result != "ok":
        destination.unlink(missing_ok=True)
        raise RuntimeError(f"SQLite backup failed integrity check for {source}")


def _copy_verified(source: Path, destination: Path, kind: str) -> dict:
    if kind == "sqlite":
        _sqlite_backup(source, destination)
        digest = file_hash(destination)
        if sqlite_content_hash(source) != sqlite_content_hash(destination):
            destination.unlink(missing_ok=True)
            raise RuntimeError(f"SQLite backup content verification failed for {source}")
    elif kind == "directory":
        if any(p.is_symlink() for p in source.rglob("*")):
            raise ValueError(f"refusing symlink inside runtime data directory: {source}")
        shutil.copytree(source, destination, symlinks=False)
        digest = tree_hash(destination)
    elif kind == "secret":
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp = destination.with_name(destination.name + ".new")
        with source.open("rb") as src, tmp.open("wb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, destination)
        if not filecmp.cmp(source, destination, shallow=False):
            destination.unlink(missing_ok=True)
            raise RuntimeError("Kite environment copy verification failed")
        digest = None
    else:
        raise ValueError(f"unsupported migration kind: {kind}")
    if kind == "directory" and digest != tree_hash(source):
        raise RuntimeError(f"copy verification failed for {source}")
    record = {"source": str(source), "destination": str(destination), "kind": kind}
    if digest is not None:
        record["sha256"] = digest
    return record


def _copy_backup(source: Path, backup: Path, kind: str) -> None:
    if kind == "sqlite":
        _sqlite_backup(source, backup)
    elif kind == "directory":
        if any(p.is_symlink() for p in source.rglob("*")):
            raise ValueError(f"refusing symlink inside runtime data directory: {source}")
        shutil.copytree(source, backup, symlinks=False)
    else:
        backup.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as src, backup.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        os.chmod(backup, 0o600)


def _runtime_env(destinations: dict[str, Path]) -> bytes:
    athena = destinations["athena_data"]
    values = (f"ORCHESTRATOR_DB_PATH={destinations['orchestrator_db']}",
              f"TRACKER_DB_PATH={destinations['tracker_db']}",
              f"ATHENA_DATA_DIR={athena}",
              # Athena's platform_service resolves these independently of
              # ATHENA_DATA_DIR. Keep every writable store under the migrated
              # data root rather than silently recreating checkout-local data.
              f"DATA_DIR={athena}",
              f"DB_PATH={athena / 'news.db'}",
              f"CHROMA_DIR={athena / 'chroma'}",
              f"UPLOADS_DIR={athena / 'uploads'}",
              f"MODELS_DIR={athena / 'models'}",
              f"LOGS_DIR={athena / 'logs'}",
              f"TICKERS_DIR={athena / 'tickers'}",
              f"ZERODHA_DIR={athena / 'zerodha'}",
              f"ATHENA_KITE_ENV_FILE={destinations['kite_env']}")
    return ("\n".join(values) + "\n").encode()


def migrate(paths: Paths, backup: Path, *, service_uid: int | None = None, service_gid: int | None = None) -> Path:
    """Copy and verify state, install runtime path env, then remove the checkout copies.

    Caller must have stopped services; CLI enforces this precondition. A backup
    with original modes is retained outside the checkout for rollback.
    """
    sources = [("orchestrator_db", paths.orchestrator_db, "sqlite"),
               ("tracker_db", paths.tracker_db, "sqlite"),
               ("athena_data", paths.athena_data, "directory"),
               ("kite_env", paths.kite_source, "secret")]
    if backup.exists():
        raise FileExistsError(f"backup path already exists: {backup}")
    if not any(source.exists() for _, source, _ in sources):
        raise FileNotFoundError("no checkout-local runtime state or Kite file was found")
    backup.mkdir(parents=True, mode=0o700)
    paths.state.mkdir(parents=True, exist_ok=True, mode=0o750)
    records = []
    try:
        for name, source, kind in sources:
            if not source.exists():
                continue
            if source.is_symlink():
                raise ValueError(f"refusing symlinked runtime path: {source}")
            if kind == "secret" and not source.is_file():
                raise ValueError("Kite environment source must be a regular file")
            dest = paths.destinations()[name]
            if dest.exists():
                raise FileExistsError(f"migration destination already exists: {dest}")
            backup_path = backup / name
            _copy_backup(source, backup_path, kind)
            record = _copy_verified(source, dest, kind)
            record["backup"] = str(backup_path)
            record["mode"] = source.stat().st_mode & 0o7777
            records.append(record)

        if service_uid is not None:
            for dest in paths.destinations().values():
                if dest.exists():
                    gid = service_gid if service_gid is not None else -1
                    if dest.is_dir():
                        for child in dest.rglob("*"):
                            os.chown(child, service_uid, gid, follow_symlinks=False)
                    os.chown(dest, service_uid, gid, follow_symlinks=False)
        kite = paths.destinations()["kite_env"]
        if kite.exists():
            os.chmod(kite, 0o600)

        # This file contains paths only. It is loaded by the service units and
        # keeps secrets out of the environment file maintained by the installer.
        env_tmp = paths.runtime_env.with_name(paths.runtime_env.name + ".new")
        env_tmp.write_bytes(_runtime_env(paths.destinations()))
        os.chmod(env_tmp, 0o640)
        if service_uid is not None:
            os.chown(env_tmp, 0, service_gid if service_gid is not None else -1)
        os.replace(env_tmp, paths.runtime_env)

        manifest = {"format": "marketmind-runtime-state/1", "created_utc": datetime.now(timezone.utc).isoformat(),
                    "records": records, "runtime_env": str(paths.runtime_env)}
        (backup / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        os.chmod(backup / "manifest.json", 0o600)

        # Delete source paths only after copies, checksums, and the external path
        # configuration are durable. Parent folders are intentionally retained.
        for record in records:
            source = Path(record["source"])
            shutil.rmtree(source) if source.is_dir() else source.unlink()
        print(f"runtime state migrated: {len(records)} items; rollback backup: {backup}")
        return backup
    except Exception:
        # Keep partial copies and the backup for diagnosis/rollback. Do not emit
        # the secret or its digest in errors or logs.
        raise


def rollback(paths: Paths, backup: Path, *, service_uid: int | None = None, service_gid: int | None = None) -> None:
    manifest_path = backup / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != "marketmind-runtime-state/1":
        raise ValueError("unknown runtime-state backup format")
    records = manifest.get("records", [])
    # Validate the complete rollback before restoring any source path. Otherwise a
    # changed later data directory could be detected after earlier databases had
    # already been restored, leaving a mixed migrated/restored runtime.
    for record in records:
        source, external, saved = Path(record["source"]), Path(record["destination"]), Path(record["backup"])
        kind = record["kind"]
        if not saved.exists():
            raise FileNotFoundError(f"rollback backup is missing: {saved.name}")
        if source.exists():
            raise FileExistsError(f"rollback would overwrite existing source: {source}")
        if kind == "sqlite" and record.get("sha256") != file_hash(external):
            raise RuntimeError(f"runtime database changed since migration: {external.name}")
        if kind == "directory" and record.get("sha256") != tree_hash(external):
            raise RuntimeError(f"runtime data changed since migration: {external.name}")

    restored = []
    for record in records:
        source, external, saved = Path(record["source"]), Path(record["destination"]), Path(record["backup"])
        kind = record["kind"]
        if kind == "sqlite":
            _sqlite_backup(saved, source)
        elif kind == "directory":
            shutil.copytree(saved, source, symlinks=False)
        else:
            source.parent.mkdir(parents=True, exist_ok=True)
            with saved.open("rb") as src, source.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            os.chmod(source, 0o600)
        restored.append((source, record["mode"]))

    # Restore the original defaults by removing only the generated path file.
    paths.runtime_env.unlink(missing_ok=True)
    for source, mode in restored:
        if source.exists() and source.is_file() and source.name != ".env.local":
            os.chmod(source, mode)
        if service_uid is not None and source.exists():
            gid = service_gid if service_gid is not None else -1
            if source.is_dir():
                for child in source.rglob("*"):
                    os.chown(child, service_uid, gid, follow_symlinks=False)
            os.chown(source, service_uid, gid, follow_symlinks=False)
    print(f"runtime state rollback restored: {len(restored)} items")


def _cli_paths() -> Paths:
    repo = Path(os.getenv("RUNTIME_STATE_REPO", "/opt/marketmind")).resolve()
    state = Path(os.getenv("RUNTIME_STATE_ROOT", "/var/lib/mia")).resolve()
    return Paths(repo, state)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("migrate", help="move checkout-local data to /var/lib/mia")
    m.add_argument("--services-stopped", action="store_true", help="confirm all MarketMind services are stopped")
    r = sub.add_parser("rollback", help="restore checkout-local state from a migration backup")
    r.add_argument("backup", type=Path)
    r.add_argument("--services-stopped", action="store_true", help="confirm all MarketMind services are stopped")
    args = parser.parse_args(argv)
    if not args.services_stopped:
        parser.error("stop MarketMind services manually, then pass --services-stopped; this tool never stops or restarts services")
    if os.geteuid() != 0:
        parser.error("run as root so the migration can set the runtime owner and Kite file mode")
    paths = _cli_paths()
    try:
        user = __import__("pwd").getpwnam(os.getenv("MIA_USER", "mia"))
        if args.command == "migrate":
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            migrate(paths, paths.state / "backups" / f"runtime-state-{stamp}", service_uid=user.pw_uid, service_gid=user.pw_gid)
        else:
            rollback(paths, args.backup, service_uid=user.pw_uid, service_gid=user.pw_gid)
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"runtime-state: {type(exc).__name__}; no secret contents were printed\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
