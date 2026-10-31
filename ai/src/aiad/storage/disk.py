"""Data size and free disk space per AIAD store, with an early warning before a disk fills (board T-159).

Read-only: sizes come from file sizes and simple SQL counts; nothing is deleted or vacuumed here.
Thresholds (environment of aiad-api):
  AIAD_DISK_WARN_FREE_GB        warn when a store's filesystem has less free space than this (default 5)
  AIAD_DISK_WARN_FREE_PERCENT   ... or less than this share free (default 10)
  AIAD_DISK_HOST_PATH           under WSL: a path on the Windows drive that holds the WSL virtual disk (e.g. /mnt/c)

WSL virtual disk (T-221): a store on WSL's ext4 root lives in a VHDX whose size is a virtual ceiling (~1 TB), not
the Windows drive behind it, so its "free" figure says nothing about when the disk really fills. Such filesystems
are marked `virtual_disk`; the days-until-full projection then uses the free space of AIAD_DISK_HOST_PATH when it
is set (and warns when that drive is low), and is otherwise reported as unknown instead of a meaningless number.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

GB = 1_000_000_000
MAX_WALK_FILES = 20_000  # a directory walk stops here and reports "at least"


def thresholds() -> dict[str, float]:
    def num(name: str, default: float) -> float:
        try:
            return max(0.0, float(os.environ.get(name, default)))
        except ValueError:
            return default
    return {"free_gb": num("AIAD_DISK_WARN_FREE_GB", 5.0), "free_percent": num("AIAD_DISK_WARN_FREE_PERCENT", 10.0)}


def sqlite_bytes(path: Path) -> int | None:
    """Database file plus its WAL and shared-memory files; None when the database does not exist."""
    if not path.exists():
        return None
    return sum(p.stat().st_size for p in (path, Path(f"{path}-wal"), Path(f"{path}-shm")) if p.exists())


def dir_bytes(root: Path) -> tuple[int | None, bool]:
    """(bytes, complete). Symlinks are not followed."""
    if not root.is_dir():
        return None, True
    total, seen = 0, 0
    for base, dirs, files in os.walk(root, followlinks=False):
        for name in files:
            seen += 1
            if seen > MAX_WALK_FILES:
                return total, False
            try:
                total += (Path(base) / name).lstat().st_size
            except OSError:
                continue
    return total, True


def _scalar(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> Any:
    try:
        return conn.execute(sql, params).fetchone()[0]
    except sqlite3.Error:
        return None


def _existing_anchor(path: Path) -> Path:
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return path


def filesystem(path: Path, limits: dict[str, float] | None = None) -> dict[str, Any]:
    limits = limits or thresholds()
    anchor = _existing_anchor(path)
    try:
        usage = shutil.disk_usage(anchor)
    except OSError as exc:
        return {"path": str(anchor), "available": False, "detail": exc.strerror or str(exc)}
    free_pct = round(usage.free / usage.total * 100, 1) if usage.total else None
    low = usage.free < limits["free_gb"] * GB or (free_pct is not None and free_pct < limits["free_percent"])
    return {"path": str(anchor), "available": True, "total": usage.total, "used": usage.used, "free": usage.free,
            "free_percent": free_pct, "warn": low, "device": _device(anchor)}


VIRTUAL_DISK_NOTE = ("WSL virtual disk: free space is the virtual disk's ceiling, not the Windows drive behind it; "
                     "set AIAD_DISK_HOST_PATH (e.g. /mnt/c) to project from the real drive")
_WINDOWS_BACKED = {"9p", "v9fs", "drvfs", "virtiofs"}   # WSL mounts that are Windows drives themselves


def _fs_type(path: Path) -> str | None:
    import psutil
    try:
        parts = psutil.disk_partitions(all=True)
    except (OSError, psutil.Error):
        return None
    best = max((p for p in parts if path.as_posix() == p.mountpoint
                or path.as_posix().startswith(p.mountpoint.rstrip("/") + "/")),
               key=lambda p: len(p.mountpoint), default=None)
    return best.fstype if best else None


def is_wsl_virtual_disk(path: Path, environment: str | None = None,
                        fs_type_of: Callable[[Path], str | None] = _fs_type) -> bool:
    """True for a filesystem inside WSL's VHDX (ext4 root; also when the type is unknown under WSL), False for
    Windows-drive mounts (/mnt/c, 9p) and outside WSL."""
    if environment is None:
        from aiad.hardware.detector import detect_environment
        environment = detect_environment()
    if environment != "wsl":
        return False
    kind = fs_type_of(path)
    return kind not in _WINDOWS_BACKED if kind else True


def _device(path: Path) -> int | None:
    try:
        return path.stat().st_dev
    except OSError:
        return None


def _host_filesystem(limits: dict[str, float]) -> dict[str, Any] | None:
    raw = os.environ.get("AIAD_DISK_HOST_PATH", "").strip()
    if not raw:
        return None
    fs = filesystem(Path(raw), limits)
    if not fs.get("available"):
        return None
    return {k: fs[k] for k in ("path", "total", "free", "free_percent", "warn")}


def request_log_stats(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    from aiad.intelligence.request_log import COMPACTED

    now = now or datetime.now(UTC)
    week = (now - timedelta(days=7)).isoformat()
    return {
        "rows": _scalar(conn, "SELECT COUNT(*) FROM intelligence_requests") or 0,
        "detailed_rows": _scalar(conn, "SELECT COUNT(*) FROM intelligence_requests WHERE context_json != ?",
                                 (COMPACTED,)) or 0,
        "detail_bytes": _scalar(conn, "SELECT COALESCE(SUM(LENGTH(context_json) + LENGTH(COALESCE(result_json, ''))), 0) "
                                      "FROM intelligence_requests WHERE context_json != ?", (COMPACTED,)) or 0,
        "bytes_last_7_days": _scalar(conn, "SELECT COALESCE(SUM(LENGTH(context_json) + LENGTH(COALESCE(result_json, ''))), 0) "
                                           "FROM intelligence_requests WHERE created_at >= ?", (week,)) or 0,
        "oldest": _scalar(conn, "SELECT MIN(created_at) FROM intelligence_requests"),
    }


def knowledge_stats(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        return {}
    try:
        return {"documents": _scalar(conn, "SELECT COUNT(*) FROM rag_documents"),
                "chunks": _scalar(conn, "SELECT COUNT(*) FROM rag_chunks"),
                "revisions": _scalar(conn, "SELECT COUNT(*) FROM rag_revisions"),
                "query_cache_rows": _scalar(conn, "SELECT COUNT(*) FROM rag_query_cache"),
                "query_cache_bytes": _scalar(conn, "SELECT COALESCE(SUM(LENGTH(result_json)), 0) FROM rag_query_cache")}
    finally:
        conn.close()


def report(data_dir: Path, conn: sqlite3.Connection, *, knowledge_db: Path, archive_dir: Path | None,
           models_bytes: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Every store AIAD writes, its size, and the free space of the filesystem it lives on."""
    limits = thresholds()
    aiad_db = data_dir / "aiad.sqlite3"
    log = request_log_stats(conn, now)
    repo_bytes, repo_complete = dir_bytes(data_dir / "repo-index")
    stores: list[dict[str, Any]] = [
        {"id": "aiad-db", "name": "AI database (request log, observations, reference ledger)",
         "path": str(aiad_db), "bytes": sqlite_bytes(aiad_db), "details": log,
         "retention": "request detail kept for the detail window, then compacted (summary kept)"},
        {"id": "knowledge", "name": "Knowledge store (documents, revisions, search cache)",
         "path": str(knowledge_db), "bytes": sqlite_bytes(knowledge_db), "details": knowledge_stats(knowledge_db),
         "retention": "documents kept until a host purges a source type; search cache expires by itself"},
        {"id": "repo-index", "name": "Repository index (attached projects)", "path": str(data_dir / "repo-index"),
         "bytes": repo_bytes, "complete": repo_complete, "details": {},
         "retention": "rebuilt on attach/reindex; removed when a project is detached"},
    ]
    if archive_dir is not None:
        size, complete = dir_bytes(archive_dir)
        stores.append({"id": "archive", "name": "Reference archive (screenshots, exports)", "path": str(archive_dir),
                       "bytes": size, "complete": complete, "details": {}, "retention": "kept; never deleted by the AI service"})
    if models_bytes is not None:
        stores.append({"id": "models", "name": "Local models (Ollama; managed by Ollama)", "path": None,
                       "bytes": models_bytes, "details": {}, "retention": "managed by Ollama; the AI service never removes models"})

    filesystems: dict[Any, dict[str, Any]] = {}
    for store in stores:
        if store["path"] is None:
            continue
        fs = filesystem(Path(store["path"]), limits)
        key = fs.get("device") or fs["path"]
        filesystems.setdefault(key, {**fs, "stores": []})["stores"].append(store["id"])
        store["filesystem"] = key if isinstance(key, str) else str(key)
    fs_list = []
    for key, fs in filesystems.items():
        fs = {k: v for k, v in fs.items() if k != "device"}
        fs["id"] = key if isinstance(key, str) else str(key)
        fs_list.append(fs)

    warnings = []
    daily = (log["bytes_last_7_days"] or 0) / 7
    for fs in fs_list:
        if not fs.get("available"):
            warnings.append(f"Cannot read free space for {fs['path']}: {fs.get('detail')}")
        elif fs["warn"]:
            warnings.append(f"Low disk space on {fs['path']}: {fs['free'] / GB:.1f} GB free ({fs['free_percent']}%). "
                            "Shorten request detail retention or free space before the disk fills.")
        if fs.get("available") and is_wsl_virtual_disk(Path(fs["path"])):
            fs["virtual_disk"] = True
            fs["note"] = VIRTUAL_DISK_NOTE
            host = _host_filesystem(limits)
            if host is not None:
                fs["host"] = host
                if host["warn"]:
                    warnings.append(f"Low disk space on the Windows drive behind WSL ({host['path']}): "
                                    f"{host['free'] / GB:.1f} GB free ({host['free_percent']}%).")
        if not (fs.get("available") and "aiad-db" in fs["stores"]):
            continue
        free = fs["host"]["free"] if fs.get("host") else None if fs.get("virtual_disk") else fs["free"]
        if free is None:
            fs["projection"] = "unknown: " + VIRTUAL_DISK_NOTE
        elif daily > 0:
            fs["days_until_full_at_request_rate"] = int(free / daily)
    return {"data_dir": str(data_dir), "stores": stores, "filesystems": fs_list, "thresholds": limits,
            "request_log_bytes_per_day": int(daily), "warnings": warnings}
