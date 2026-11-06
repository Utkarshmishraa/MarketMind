"""Laptop archive receiver (C-09 / T-767, ADR-C7). Stdlib only.

    python -m data_backup.receiver pull   --source <outbox> --inbox <inbox> [--floor-gb 20]
    python -m data_backup.receiver status --source <outbox> --inbox <inbox>

A *batch* is one folder in the source outbox written by ``data_backup.snapshot`` (``manifest.json`` with a SHA-256
per file, ``data/`` and ``COMPLETE`` written last). The receiver pulls complete batches oldest first into
``<inbox>/<batch>/`` and, only when every file matches its manifest SHA-256, marks the copy ``RECEIVED`` and
acknowledges the batch to the source (``ACK``), after which the VM may release it under its retention rules.

* Resumable: a file is written to ``<name>.part`` and continued from its length on the next run; a finished file
  already in the inbox with the right SHA-256 is not read again.
* Verified: a copy whose SHA-256 differs is discarded (only the receiver's own ``.part``) and the batch is neither
  marked nor acknowledged; the next run fetches it again.
* Disk budget (owner, 15 Oct 2026: the PC filled 400 GB): before each file the receiver checks that the inbox disk
  keeps ``floor`` bytes free after the download; otherwise it stops, downloads nothing more and reports what is pending.
* Safe paths: a manifest path that is absolute or leaves the batch folder (``..``) rejects the whole batch.
* Never deletes or overwrites received data; the external-disk copy is a separate copy-only step (T-769).

The source is an interface (``DirSource``: a folder on this machine, a mounted share or a synced staging folder). The
transport from the cloud VM over Tailscale is added with the VM (M2); it only has to provide the same five methods.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Iterator

CHUNK = 1 << 20
SHA = re.compile(r"^[0-9a-f]{64}$")
BATCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
DEFAULT_FLOOR_GB = 20.0   # deploy/ops.conf DISK_WARN_GB: never download into the disk guard's warning band


class DirSource:
    """A source outbox that is a folder: ``<root>/<batch>/{manifest.json, COMPLETE, data/...}``."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def batches(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir()
                      if p.is_dir() and BATCH.match(p.name) and (p / "COMPLETE").is_file() and (p / "manifest.json").is_file())

    def manifest(self, batch: str) -> dict:
        return json.loads((self.root / batch / "manifest.json").read_text(encoding="utf-8"))

    def read(self, batch: str, path: str, offset: int) -> Iterator[bytes]:
        with (self.root / batch / "data" / path).open("rb") as fh:
            fh.seek(offset)
            for block in iter(lambda: fh.read(CHUNK), b""):
                yield block

    def acknowledged(self, batch: str) -> bool:
        return (self.root / batch / "ACK").is_file()

    def acknowledge(self, batch: str, receipt: dict) -> None:
        (self.root / batch / "ACK").write_text(json.dumps(receipt), encoding="utf-8")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _entries(manifest: dict) -> list[dict]:
    """The manifest's files, each checked: a relative POSIX path inside the batch, a size and a SHA-256."""
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, list):
        raise ValueError("manifest has no file list")
    out = []
    for e in files:
        # T-3028: a compressed entry's file is its stored <path>.gz (sha256 and bytes are the stored file's)
        path = (e.get("stored") or e.get("path")) if isinstance(e, dict) else None
        size, digest = (e.get("bytes"), e.get("sha256")) if isinstance(e, dict) else (None, None)
        p = PurePosixPath(path) if isinstance(path, str) and path else None
        if p is None or p.is_absolute() or ".." in p.parts or "\\" in path or ":" in path:
            raise ValueError(f"unsafe path in manifest: {path!r}")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0 or not isinstance(digest, str) or not SHA.match(digest):
            raise ValueError(f"bad size or sha256 for {path}")
        out.append({"path": p.as_posix(), "bytes": size, "sha256": digest})
    return out


def _done(inbox: Path, batch: str) -> bool:
    return (inbox / batch / "RECEIVED").is_file()


def _left(inbox: Path, batch: str, entries: list[dict]) -> int:
    """Bytes still to download for a batch (a finished file counts zero, a ``.part`` counts what is missing)."""
    total = 0
    for e in entries:
        target = inbox / batch / "data" / e["path"]
        if target.is_file() and target.stat().st_size == e["bytes"]:
            continue
        part = target.with_name(target.name + ".part")
        have = part.stat().st_size if part.is_file() and part.stat().st_size <= e["bytes"] else 0
        total += e["bytes"] - have
    return total


def status(source, inbox: Path) -> dict:
    """What is pending, without downloading anything."""
    pending, problems = [], []
    for batch in source.batches():
        if not isinstance(batch, str) or not BATCH.match(batch) or _done(inbox, batch):
            continue
        try:
            entries = _entries(source.manifest(batch))
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            problems.append(f"{batch}: {exc}")
            continue
        pending.append({"batch": batch, "files": len(entries), "bytes_left": _left(inbox, batch, entries)})
    return {"pending": pending, "pending_bytes": sum(p["bytes_left"] for p in pending), "problems": problems}


def pull(source, inbox: Path, floor_bytes: int, free: Callable[[Path], int] | None = None,
         now: Callable[[], datetime] | None = None) -> dict:
    """Pull every complete batch (oldest first). Returns received / acknowledged batches, problems, the refusal reason
    if the disk budget stopped the run, and what is still pending."""
    inbox = Path(inbox)
    inbox.mkdir(parents=True, exist_ok=True)
    free = free or (lambda p: shutil.disk_usage(p).free)
    now = now or (lambda: datetime.now(timezone.utc))
    received, acked, problems, refused = [], [], [], None
    for batch in source.batches():
        if refused:
            break
        if not isinstance(batch, str) or not BATCH.match(batch):
            problems.append(f"{batch!r}: rejected (unsafe batch name)")
            continue
        if _done(inbox, batch):
            if not source.acknowledged(batch):          # received earlier but the ACK did not reach the source
                source.acknowledge(batch, json.loads((inbox / batch / "RECEIVED").read_text(encoding="utf-8")))
                acked.append(batch)
            continue
        try:
            manifest = source.manifest(batch)
            entries = _entries(manifest)
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            problems.append(f"{batch}: rejected ({exc})")
            continue
        ok = True
        for e in entries:
            target = inbox / batch / "data" / e["path"]
            if target.is_file():
                if target.stat().st_size == e["bytes"] and _sha256(target) == e["sha256"]:
                    continue
                problems.append(f"{batch}/{e['path']}: a different file is already in the inbox; not overwritten")
                ok = False
                break
            part = target.with_name(target.name + ".part")
            offset = part.stat().st_size if part.is_file() else 0
            if offset > e["bytes"]:
                part.unlink()                            # our own partial, longer than the file: start again
                offset = 0
            need = e["bytes"] - offset
            if free(inbox) - need < floor_bytes:
                refused = (f"free space would drop below the {floor_bytes / 1e9:.1f} GB floor "
                           f"({batch}/{e['path']} needs {need / 1e6:.1f} MB); nothing more downloaded")
                ok = False
                break
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with part.open("ab") as fh:
                    for block in source.read(batch, e["path"], offset):
                        fh.write(block)
            except OSError as exc:
                problems.append(f"{batch}/{e['path']}: transfer stopped ({type(exc).__name__}); resumes next run")
                ok = False
                break
            if part.stat().st_size != e["bytes"] or _sha256(part) != e["sha256"]:
                part.unlink()                            # never keep or acknowledge a copy that is not the original
                problems.append(f"{batch}/{e['path']}: SHA-256 or size differs from the manifest; fetched again next run")
                ok = False
                break
            part.replace(target)
        if not ok:
            continue
        receipt = {"batch": batch, "received_at": now().isoformat(timespec="seconds"), "files": len(entries),
                   "bytes": sum(e["bytes"] for e in entries),
                   "manifest_sha256": hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()}
        # the received copy is itself a complete snapshot: snapshot.verify / drill restore from it directly
        (inbox / batch / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        (inbox / batch / "COMPLETE").write_text(receipt["received_at"], encoding="utf-8")
        (inbox / batch / "RECEIVED").write_text(json.dumps(receipt), encoding="utf-8")
        source.acknowledge(batch, receipt)
        received.append(batch)
        acked.append(batch)
    left = status(source, inbox)
    return {"received": received, "acknowledged": acked, "problems": problems + left["problems"], "refused": refused,
            "pending": left["pending"], "pending_bytes": left["pending_bytes"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("pull", "status"):
        p = sub.add_parser(name)
        p.add_argument("--source", required=True)
        p.add_argument("--inbox", required=True)
        if name == "pull":
            p.add_argument("--floor-gb", type=float, default=DEFAULT_FLOOR_GB)
    args = ap.parse_args(argv)
    source, inbox = DirSource(Path(args.source)), Path(args.inbox)
    if args.cmd == "status":
        print(json.dumps(status(source, inbox)))
        return 0
    result = pull(source, inbox, int(args.floor_gb * 1e9))
    print(json.dumps(result))
    return 0 if not result["problems"] and not result["refused"] else 1


if __name__ == "__main__":
    sys.exit(main())
