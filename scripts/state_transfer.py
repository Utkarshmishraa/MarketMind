#!/usr/bin/env python3
"""Move a whole MarketMind install (its data, not its secrets) from one WSL instance to another.

    state_transfer.py export <file.tgz>             (old owner's WSL, root; services keep running)
    state_transfer.py import <file.tgz> [--yes]     (new owner's WSL, root; stops, restores, starts the services)

Use case (user, 7 Oct 2026): the live laptop has two Windows accounts and WSL distributions are per account, so moving
the live stack from one account to the other means moving its data between two Ubuntu-22.04 instances.

What moves: every file in the MarketMind checkout that git does not track (databases, recorder sessions, Insight cache
and archive, Athena data, signal-engine state ...), minus build output, plus /var/lib/aiad, /var/lib/marketmind and the
non-hidden entries of /var/lib/mia (the service user's home: its .cache/.npm/.config are rebuildable or hold logins).
SQLite databases are copied with the backup API (consistent while the services run; no -wal/-shm carried).

Never moved: /etc (Kite keys and the other secrets in /etc/mia/*.env), .env files, tokens, keys, cookies, credentials
(refused by path, listed in the summary) and symlinks. After an import the Kite API key/secret are entered again once in
Settings, and LAN/remote access is switched on again if it was on.

Import verifies every sha256 before it touches anything, saves the current data to
/var/lib/marketmind/state-backups/before-import-<time>.tgz, then restores with the recorded owner and mode.

Test overrides: STATE_REPO (checkout, default the target of /opt/mia/..), STATE_VARLIB (colon-separated roots),
STATE_BACKUP_DIR, STATE_SYSTEMCTL=0 (do not stop/start units).
"""
from __future__ import annotations

import argparse
import grp
import hashlib
import io
import json
import os
import pwd
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

IST = timezone(timedelta(hours=5, minutes=30))
FORMAT = "marketmind-state/1"
# Rebuilt by the installer; never data.
BUILD = re.compile(r"(^|/)(node_modules|\.venv|venv|__pycache__|\.next|\.turbo|\.pytest_cache|\.mypy_cache|"
                   r"\.ruff_cache|dist|build|[^/]+\.egg-info)(/|$)")
SECRET = re.compile(r"(^|/)\.env|\.env(\.|$)|token|secret|credential|passw|api[_-]?key|cookie|\.netrc$|id_rsa|"
                    r"(^|/)\.ssh(/|$)|\.pem$|\.key$|\.p12$|\.pfx$|(^|/)auth\.json$", re.I)
SQLITE_HEADER = b"SQLite format 3\x00"
SIDECAR = re.compile(r"-(wal|shm|journal)$")
UNIT_GLOBS = ("mia-*", "aiad-*", "marketmind-*")


def die(msg: str, code: int = 1) -> None:
    print(f"state: {msg}", file=sys.stderr)
    sys.exit(code)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def repo_root() -> Path:
    if os.getenv("STATE_REPO"):
        return Path(os.environ["STATE_REPO"]).resolve()
    return Path("/opt/mia").resolve().parent          # /opt/mia -> /opt/marketmind/mia


def backup_dir() -> Path:
    return Path(os.getenv("STATE_BACKUP_DIR", "/var/lib/marketmind/state-backups"))


def varlib_roots() -> list[tuple[Path, bool]]:
    """(root, hidden entries allowed). /var/lib/mia is the service user's home: only its non-hidden entries are data."""
    if os.getenv("STATE_VARLIB"):
        return [(Path(p), True) for p in os.environ["STATE_VARLIB"].split(":") if p]
    return [(Path("/var/lib/mia"), False), (Path("/var/lib/aiad"), True), (Path("/var/lib/marketmind"), True)]


def is_sqlite(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(16) == SQLITE_HEADER
    except OSError:
        return False


# ── what belongs to the state ────────────────────────────────────────────────
def collect() -> tuple[list[tuple[str, Path]], list[str]]:
    """[(archive name, source path)], [refused]. Archive names: repo/<rel> or abs/<path without leading />."""
    items: list[tuple[str, Path]] = []
    refused: list[str] = []
    skip_backups = backup_dir().resolve()

    def consider(name: str, path: Path, rel: str) -> None:
        if BUILD.search(rel) or SIDECAR.search(rel):
            return
        if path.is_symlink():
            refused.append(f"{path} (symlink)")
        elif not path.is_file():
            return
        elif SECRET.search(rel):
            refused.append(f"{path} (secret-like name)")
        else:
            items.append((name, path))

    repo = repo_root()
    res = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(repo), "ls-files", "-z", "--others"],
                         capture_output=True)
    if res.returncode != 0:
        die(f"git ls-files failed in {repo}: {res.stderr.decode(errors='replace').strip()}")
    for rel in sorted(filter(None, res.stdout.decode("utf-8", "surrogateescape").split("\0"))):
        consider(f"repo/{rel}", repo / rel, rel)

    for root, hidden_ok in varlib_roots():
        if not root.is_dir():
            continue
        for dirpath, dirs, files in os.walk(root, followlinks=False):
            here = Path(dirpath)
            if here == root and not hidden_ok:
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                files = [f for f in files if not f.startswith(".")]
            dirs[:] = [d for d in dirs if (here / d).resolve() != skip_backups]
            for d in list(dirs):
                if (here / d).is_symlink():
                    refused.append(f"{here / d} (symlink)")
                    dirs.remove(d)
            for f in sorted(files):
                p = here / f
                consider("abs/" + str(p).lstrip("/"), p, str(p.relative_to(root)))
    return items, refused


def db_copy(src: Path, dst: Path) -> dict:
    """Consistent online copy: backup API from a read-only connection; the live writers keep running."""
    source = sqlite3.connect("file:" + urllib.parse.quote(str(src)) + "?mode=ro", uri=True, timeout=30)
    try:
        source.execute("PRAGMA busy_timeout=30000")
        target = sqlite3.connect(dst)
        try:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            check = target.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            target.close()
    finally:
        source.close()
    if check != "ok":
        raise RuntimeError(f"quick_check on the copy of {src} returned {check}")
    return {"quick_check": check}


def owner_of(st: os.stat_result) -> tuple[str, str]:
    try:
        user = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        user = str(st.st_uid)
    try:
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        group = str(st.st_gid)
    return user, group


def write_archive(out: Path, quiet: bool = False) -> dict:
    items, refused = collect()
    out.parent.mkdir(parents=True, exist_ok=True)
    manifest = {"format": FORMAT, "host": socket.gethostname(), "created": datetime.now(IST).isoformat(timespec="seconds"),
                "repo": str(repo_root()), "files": [], "refused": refused}
    total = 0
    with tempfile.TemporaryDirectory(prefix="mm-state-") as tmp:
        tmp_out = Path(tmp) / "state.tgz"
        with tarfile.open(tmp_out, "w:gz", compresslevel=6) as tar:
            for i, (name, src) in enumerate(items):
                try:
                    st = src.stat()
                    staged = src
                    kind = "file"
                    if src.suffix.lower() in (".sqlite3", ".sqlite", ".db") and is_sqlite(src):
                        staged = Path(tmp) / f"db-{i}"
                        db_copy(src, staged)
                        kind = "sqlite"
                    digest = sha256(staged)
                    tar.add(str(staged), arcname=name, recursive=False)
                except (OSError, sqlite3.Error, RuntimeError) as exc:
                    refused.append(f"{src} (unreadable: {exc})")
                    continue
                user, group = owner_of(st)
                size = staged.stat().st_size
                total += size
                manifest["files"].append({"name": name, "sha256": digest, "size": size, "mode": st.st_mode & 0o7777,
                                          "user": user, "group": group, "kind": kind})
                if staged != src:
                    staged.unlink()
            blob = json.dumps(manifest, indent=1).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size = len(blob)
            info.mtime = int(datetime.now().timestamp())
            tar.addfile(info, io.BytesIO(blob))
        shutil.move(str(tmp_out), out)
    os.chmod(out, 0o600)
    if not quiet:
        dbs = sum(1 for f in manifest["files"] if f["kind"] == "sqlite")
        print(f"state: {len(manifest['files'])} files ({dbs} databases, {total / 1e6:.1f} MB before compression) -> {out}")
        for r in refused:
            print(f"state:   not moved: {r}")
        print("state: NOTE this file holds your trades and decisions. Keep it on this PC and delete it after the import.")
    return manifest


# ── import ───────────────────────────────────────────────────────────────────
def target_path(name: str, repo: Path) -> Path:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or len(p.parts) < 2 or p.parts[0] not in ("repo", "abs"):
        raise ValueError(f"refusing archive entry {name!r}")
    rest = PurePosixPath(*p.parts[1:])
    return repo / rest if p.parts[0] == "repo" else Path("/") / rest


def systemctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", *args], capture_output=True, text=True)


def active_units() -> list[str]:
    res = systemctl("list-units", "--plain", "--no-legend", "--state=active", "--type=service,timer", *UNIT_GLOBS)
    return [line.split()[0] for line in res.stdout.splitlines() if line.strip()]


def restore(archive: Path, assume_yes: bool) -> None:
    repo = repo_root()
    with tarfile.open(archive, "r:gz") as tar, tempfile.TemporaryDirectory(prefix="mm-state-in-", dir="/var/tmp") as tmp:
        try:
            manifest = json.load(tar.extractfile("manifest.json"))
        except (KeyError, TypeError, ValueError):
            die(f"{archive} is not a MarketMind state file (no manifest.json)")
        if manifest.get("format") != FORMAT:
            die(f"unknown format {manifest.get('format')!r} (expected {FORMAT})")
        members = {m.name: m for m in tar.getmembers()}
        plan = []
        for f in manifest["files"]:
            m = members.get(f["name"])
            if m is None or not m.isfile():
                die(f"{f['name']} is listed in the manifest but missing from the archive")
            dst = target_path(f["name"], repo)
            staged = Path(tmp) / f"f{len(plan)}"
            with tar.extractfile(m) as src, open(staged, "wb") as out:
                shutil.copyfileobj(src, out)
            if sha256(staged) != f["sha256"]:
                die(f"checksum mismatch for {f['name']}; nothing was changed")
            plan.append((f, staged, dst))
        print(f"state: {archive.name}: {len(plan)} files from {manifest['host']} ({manifest['created']}), all checksums OK")
        if not assume_yes:
            print("state: this REPLACES the data of this MarketMind install. Type MOVE to continue:", end=" ", flush=True)
            if sys.stdin.readline().strip() != "MOVE":
                die("cancelled; nothing was changed", 2)

        use_systemctl = os.getenv("STATE_SYSTEMCTL", "1") != "0"
        units = active_units() if use_systemctl else []
        if units:
            timers = [u for u in units if u.endswith(".timer")]
            for group in (timers, [u for u in units if u not in timers]):
                if group:
                    systemctl("stop", *group)
            print(f"state: stopped {len(units)} units")
        try:
            stamp = datetime.now(IST).strftime("%Y%m%d-%H%M%S")
            saved = backup_dir() / f"before-import-{stamp}.tgz"
            write_archive(saved, quiet=True)
            print(f"state: current data saved to {saved}")
            for f, staged, dst in plan:
                dst.parent.mkdir(parents=True, exist_ok=True)
                if f["kind"] == "sqlite":
                    for side in ("-wal", "-shm", "-journal"):
                        Path(str(dst) + side).unlink(missing_ok=True)
                shutil.copyfile(staged, dst)
                os.chmod(dst, f["mode"])
                try:
                    shutil.chown(dst, f["user"], f["group"])
                except (LookupError, PermissionError, OSError):
                    pst = dst.parent.stat()
                    try:
                        os.chown(dst, pst.st_uid, pst.st_gid)
                    except OSError:
                        pass
            print(f"state: restored {len(plan)} files")
        finally:
            if units:
                timers = [u for u in units if u.endswith(".timer")]
                systemctl("start", "marketmind.target")
                for group in ([u for u in units if u not in timers], timers):
                    if group:
                        systemctl("start", *group)
                print("state: services started again")
    for r in manifest.get("refused", []):
        print(f"state:   was not moved: {r}")
    print("state: next: enter the Kite API key/secret once in Settings > Zerodha, then log in to Kite as usual.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("file", type=Path)
    i = sub.add_parser("import")
    i.add_argument("file", type=Path)
    i.add_argument("--yes", action="store_true")
    args = ap.parse_args(argv)
    if os.geteuid() != 0 and not os.getenv("STATE_REPO"):
        die("run as root: wsl -u root -- python3 .../state_transfer.py ...")
    if args.cmd == "export":
        write_archive(args.file)
    else:
        if not args.file.is_file():
            die(f"{args.file} not found")
        restore(args.file, args.yes)


if __name__ == "__main__":
    main()
