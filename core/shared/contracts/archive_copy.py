"""T-3028 (owner 6 Nov 2026: "data on D drive only to be deleted once a copy is done on external drive"): the one
answer to "may this day of raw market data leave a live store". Standard library only.

The nightly ``kite_archive`` batch (backtest.tools.kite_archive) writes each session as ``<outbox>/date=YYYY-MM-DD/``:
one compressed file per dataset plus ``manifest.json`` with each file's row count and SHA-256. The host's
deploy/docker/Mirror-Archive.ps1 verifies the day on D:, copies it to the external drive, verifies every file there
and only then writes the receipt ``mirrored.json`` into the D: day folder (the day itself stays on D: as the
compressed copy the backtests read). A day may leave a live store only when

* its manifest lists every dataset the store holds for that day (with at least the rows the caller asks for),
* every file of the manifest is on D: and matches its SHA-256, and
* the receipt says the external copy verified, for exactly this manifest (its SHA-256: a day archived again
  afterwards needs a new copy and a new receipt).

``external_copy_blocker`` returns why not, or None. The callers (market-data's snapshot prune, the collector's tick
prune) keep the day and log the reason when it is not None.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path

OUTBOX_ENV = "MIA_ARCHIVE_OUTBOX"                 # the same variable backtest.tools.kite_archive writes to
DEFAULT_OUTBOX = "/var/lib/mia/archive-outbox"
RECEIPT = "mirrored.json"
RECEIPT_SCHEMA = "mm.archive_mirror.v1"           # written by deploy/docker/Mirror-Archive.ps1


def outbox(root: Path | str | None = None) -> Path:
    return Path(root or os.getenv(OUTBOX_ENV) or DEFAULT_OUTBOX)


def day_folder(day: date | str, root: Path | str | None = None) -> Path:
    return outbox(root) / f"date={day.isoformat() if isinstance(day, date) else day}"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def external_copy_blocker(day: date | str, datasets: dict[str, int] | None = None,
                          root: Path | str | None = None) -> str | None:
    """Why ``day`` must stay in its live store, or None when its archive verifies on D: and on the external drive.
    ``datasets``: {dataset: minimum rows} the archive must hold (the rows the live store has for that day)."""
    folder = day_folder(day, root)
    manifest_path = folder / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"no archive of {folder.name} on D: ({manifest_path} missing or unreadable)"
    files = {f.get("dataset"): f for f in manifest.get("files") or [] if isinstance(f, dict)}
    for name, rows in (datasets or {}).items():
        if int(rows) <= 0:
            continue   # the live store holds none of it that day: nothing the archive must hold (lead review 6 Nov)
        entry = files.get(name)
        if not entry or entry.get("missing") or not entry.get("sha256"):
            return f"the archive of {folder.name} has no {name}"
        if int(entry.get("rows") or 0) < int(rows):
            return f"the archive of {folder.name} holds {entry.get('rows') or 0} {name} rows, the live store {rows}"
    return mirrored_blocker(folder, manifest)


def mirrored_blocker(folder: Path, manifest: dict | None = None) -> str | None:
    """Why the outbox folder ``folder`` (a Kite archive day, or a T-3112 / T-3124 run package) has no verified
    external-drive copy, or None: the receipt says verified for exactly this manifest and every manifest file is on D:
    with its SHA-256. ``manifest``: the already read manifest.json (read here when None)."""
    manifest_path = folder / "manifest.json"
    if manifest is None:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return f"no archive of {folder.name} on D: ({manifest_path} missing or unreadable)"
    try:
        receipt = json.loads((folder / RECEIPT).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        receipt = None
    if not isinstance(receipt, dict):
        return f"no verified external-drive copy of {folder.name} yet (no {RECEIPT}: Mirror-Archive.ps1 has not copied it)"
    if receipt.get("schema") != RECEIPT_SCHEMA or receipt.get("verified") is not True:
        return f"the external-drive copy of {folder.name} is not recorded as verified"
    # review 17 Nov 2026 (A1): the receipt is for THIS folder (its day) and names the external copy it checked
    if receipt.get("day") not in (None, folder.name) or ("target" in receipt and not receipt.get("target")):
        return f"the receipt in {folder.name} is for another folder or names no external copy"
    if receipt.get("manifest_sha256") != sha256_file(manifest_path):
        return f"the archive of {folder.name} changed after its external-drive copy (a new copy is needed)"
    for entry in manifest.get("files") or []:
        if not isinstance(entry, dict) or not entry.get("sha256"):
            continue
        path = folder / str(entry.get("file") or "")
        if not path.is_file():
            return f"{folder.name}/{entry.get('file')} is missing on D:"
        if sha256_file(path) != entry["sha256"]:
            return f"{folder.name}/{entry.get('file')} does not match its checksum on D:"
    return None
