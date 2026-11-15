"""T-3023: the read side of market-data's nightly option-chain archive (market_data.archive writes it, T-183).

market-data owns the chain snapshot store and its schema. After the close its archive job exports each completed
session's chain snapshots, chain rows and index snapshots into one folder per day (gzip JSON lines plus a manifest of
row counts, sizes and SHA-256 checksums), in the jobs-owned archive volume (``MIA_ARCHIVE_DIR``). A research or archive
job that needs a session's chain reads that export here, never the live store: the folder's place and its verification
are this one module (market_data.archive uses the same functions).

Fail closed: a day with no manifest, a table the manifest does not list, or a file whose size or checksum differs is
SnapshotArchiveUnavailable with its reason, never an empty day. A verified table with no rows reads as [] (the day was
archived and nothing was recorded)."""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
from typing import Iterator

from file_integrity import sha256_file
from shared.data_dirs import MARKET_DATA_CACHE_DIR

TABLE_FILES = ("chain_snapshots", "chain_rows", "index_snapshots")


class SnapshotArchiveUnavailable(Exception):
    """The day's archived chain cannot be read as verified (reason in the message)."""


def data_dir() -> Path:
    """market-data's data directory (``INSIGHT_DATA_CACHE``), as for the market-data service."""
    return Path(os.getenv("INSIGHT_DATA_CACHE", str(MARKET_DATA_CACHE_DIR)))


def archive_dir() -> Path:
    value = os.getenv("MIA_ARCHIVE_DIR", "").strip()
    return Path(value) if value else data_dir() / "archive"


def day_dir(day: str, root: Path | None = None) -> Path:
    return (root or archive_dir()) / day


def read_manifest(day: str, root: Path | None = None) -> dict | None:
    try:
        return json.loads((day_dir(day, root) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def file_problem(day: str, info: dict, root: Path | None = None) -> str | None:
    """Why one manifest file entry does not verify (missing, size or checksum), or None."""
    path = day_dir(day, root) / info["file"]
    if not path.is_file():
        return "missing"
    if path.stat().st_size != info["bytes"] or sha256_file(path) != info["sha256"]:
        return "checksum mismatch"
    return None


def verify_day(day: str, root: Path | None = None) -> tuple[bool, list[str]]:
    """True when the manifest exists and every listed file matches its size and sha256."""
    manifest = read_manifest(day, root)
    if not manifest:
        return False, ["no manifest"]
    problems = [f"{name}: {why}" for name, info in (manifest.get("files") or {}).items()
                if (why := file_problem(day, info, root))]
    return not problems, problems


def read_jsonl_gz(path: Path) -> Iterator[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


def verified_file(day: str, table: str, root: Path | None = None) -> Path:
    """The day's archived ``table`` file (gzip JSON lines) after its size and checksum match the manifest."""
    if table not in TABLE_FILES:
        raise ValueError(f"not an archived chain table: {table}")
    manifest = read_manifest(day, root)
    if not manifest:
        raise SnapshotArchiveUnavailable(f"no option-chain archive for {day}")
    info = (manifest.get("files") or {}).get(table)
    if not isinstance(info, dict) or not info.get("file"):
        raise SnapshotArchiveUnavailable(f"the {day} option-chain archive lists no {table}")
    why = file_problem(day, info, root)
    if why:
        raise SnapshotArchiveUnavailable(f"the {day} option-chain archive's {table} is {why}")
    return day_dir(day, root) / info["file"]


def day_rows(day: str, table: str, root: Path | None = None) -> list[dict]:
    """Every archived row of ``table`` for ``day`` (verified first); [] for a verified table with no rows."""
    return list(read_jsonl_gz(verified_file(day, table, root)))
