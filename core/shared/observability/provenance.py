"""T-365 (P-001 / P-002 / K-003 / K-004): which code and which configuration produced a stored record.

One ``config_id`` = sha256 over the sorted contents of every ``core/config/*.yaml`` plus ``market_calendar.json``
(each file name + bytes, a missing JSON file hashes as MISSING) plus the sorted allow-listed
behaviour environment variables (name=value). Secret-looking names (token, key, secret, password, ...) and
location-only names (URL, host, port, path, dir, file) are never part of it, so the id carries no credential.

``code_commit`` is what ``GET /version`` reports (``shared.observability.version.build_info``: ``git rev-parse`` of the
deployed checkout at process start); when that is unknown (no git in the deployed tree) a ``VERSION`` file written by
an installer next to ``core/`` or at the MarketMind root is read; otherwise ``unknown`` (never guessed).

``record(connect)`` keeps a copy of the files and env values behind each config_id in the caller's database
(``config_registry``, INSERT OR IGNORE, never deleted), so any stamped record can be reconstructed to its code commit
and configuration with ``resolve``. Read-only with respect to trading: nothing here changes a setting or a decision.
T-2145: shared plumbing (moved from orchestrator/provenance.py) so trades stamps its records without importing
decisions code. ``now`` of ``record`` / ``record_in`` is the caller's clock (decisions passes its clock seam, so a
sandbox day records simulated time); without one it is the wall clock (UTC).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

CORE_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = CORE_ROOT / "config"
JSON_FILES = ("market_calendar.json",)
ENV_PREFIXES = ("ORCHESTRATOR_", "NOTIFICATION_FORWARD", "IDEAS_", "NIFTY_CONTEXT_", "AIAD_", "MIA_",
                "SIGNAL_ENGINE_", "CANDLE_", "CONTRACT_FACTS_", "ALERT_", "ALARM_", "SESSION_", "TRACKER_")
_SECRET_MARKERS = ("TOKEN", "SECRET", "KEY", "PASSWORD", "PASSWD", "CREDENTIAL", "COOKIE", "AUTH", "PIN", "TOTP")
_LOCATION_SUFFIXES = ("_URL", "_HOST", "_PORT", "_PATH", "_DIR", "_FILE")
UNKNOWN = "unknown"
REPLAYED_INTO_LIVE = "REPLAYED_INTO_LIVE"

REGISTRY_SCHEMA = """CREATE TABLE IF NOT EXISTS config_registry (
    config_id TEXT PRIMARY KEY, first_seen_at TEXT NOT NULL, code_commit TEXT, env_keys_json TEXT NOT NULL,
    env_json TEXT NOT NULL, files_json TEXT NOT NULL)"""

_lock = threading.Lock()
_cache: dict = {"key": None, "value": None}
_recorded: set[tuple[str, str]] = set()


def behaviour_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The allow-listed, non-secret environment variables that change behaviour (sorted by name)."""
    env = os.environ if environ is None else environ
    out = {}
    for name in sorted(env):
        upper = name.upper()
        if not upper.startswith(ENV_PREFIXES):
            continue
        if any(marker in upper for marker in _SECRET_MARKERS) or upper.endswith(_LOCATION_SUFFIXES):
            continue
        out[name] = str(env[name])
    return out


def _config_paths(config_dir: Path) -> list[Path]:
    return sorted(config_dir.glob("*.yaml")) + [config_dir / name for name in JSON_FILES]


def config_files(config_dir: Path | None = None) -> dict[str, str]:
    """{file name: text} of every file in the identity; a missing JSON file is recorded as the text MISSING."""
    directory = Path(config_dir or CONFIG_DIR)
    files = {}
    for path in _config_paths(directory):
        files[path.name] = path.read_text(encoding="utf-8") if path.is_file() else "MISSING"
    return files


def config_id_of(files: Mapping[str, str], env: Mapping[str, str]) -> str:
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(b"F\0" + name.encode() + b"\0" + files[name].encode("utf-8") + b"\0")
    for name in sorted(env):
        digest.update(b"E\0" + name.encode() + b"=" + str(env[name]).encode("utf-8") + b"\0")
    return digest.hexdigest()


def effective_config(config_dir: Path | None = None, environ: Mapping[str, str] | None = None) -> dict:
    """{config_id, files, env, env_keys}. Cached on the files' (name, mtime, size) and the env values, so a stamp
    costs a few stat calls; any edit or env change produces a new id."""
    directory = Path(config_dir or CONFIG_DIR)
    env = behaviour_env(environ)
    stats = []
    for path in _config_paths(directory):
        try:
            st = path.stat()
            stats.append((path.name, st.st_mtime_ns, st.st_size))
        except OSError:
            stats.append((path.name, None, None))
    key = (str(directory), tuple(stats), tuple(env.items()))
    with _lock:
        if _cache["key"] == key:
            return _cache["value"]
    files = config_files(directory)
    value = {"config_id": config_id_of(files, env), "files": files, "env": env, "env_keys": sorted(env)}
    with _lock:
        _cache["key"], _cache["value"] = key, value
    return value


def _version_file() -> str | None:
    for path in (CORE_ROOT / "VERSION", CORE_ROOT.parent / "VERSION"):
        try:
            text = path.read_text(encoding="utf-8").strip().split()
        except OSError:
            continue
        if text:
            return text[0][:64]
    return None


def code_commit() -> str:
    """The commit GET /version reports (git of the deployed checkout), else an installer VERSION file, else unknown."""
    try:
        from shared.observability.version import build_info
        commit = build_info("provenance").get("commit")
    except Exception:  # noqa: BLE001 - provenance must never break a write path
        commit = None
    if commit and commit != UNKNOWN:
        return commit
    return _version_file() or UNKNOWN


def stamp(data_source: str | None = None, config_dir: Path | None = None) -> dict:
    """{code_commit, config_id, data_source} for one record. Never raises (unknown parts are recorded as unknown)."""
    try:
        config_id = effective_config(config_dir)["config_id"]
    except Exception:  # noqa: BLE001
        config_id = UNKNOWN
    return {"code_commit": code_commit(), "config_id": config_id, "data_source": data_source}


def record(connect, config_dir: Path | None = None, now: datetime | None = None) -> str | None:
    """Make sure the caller's database holds the files + env behind the current config_id (once per process and
    database). ``connect`` is a context manager factory (``Repository.connect`` / ``IdeaStore.connect``). Returns the
    config_id, or None when it could not be recorded (never raises)."""
    try:
        cfg = effective_config(config_dir)
        with connect() as conn:
            marker = (str(conn.execute("PRAGMA database_list").fetchone()[2]), cfg["config_id"])
            if marker in _recorded:
                return cfg["config_id"]
            record_in(conn, cfg, now)
        _recorded.add(marker)
        return cfg["config_id"]
    except Exception:  # noqa: BLE001 - evidence helper; a failure must not stop a decision or an idea
        return None


def record_in(conn, cfg: dict | None = None, now: datetime | None = None) -> str:
    """Insert (once) the registry row for ``cfg`` (default: current) inside an open transaction."""
    cfg = cfg or effective_config()
    if not _has_registry(conn):
        conn.execute(REGISTRY_SCHEMA)   # one statement: execute (executescript would commit the caller's transaction)
    conn.execute("INSERT OR IGNORE INTO config_registry (config_id, first_seen_at, code_commit, env_keys_json,"
                 " env_json, files_json) VALUES (?,?,?,?,?,?)",
                 (cfg["config_id"], (now or datetime.now(timezone.utc)).isoformat(), code_commit(),
                  json.dumps(cfg["env_keys"]), json.dumps(cfg["env"], sort_keys=True),
                  json.dumps(cfg["files"], sort_keys=True)))
    return cfg["config_id"]


def _has_registry(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='config_registry'").fetchone() is not None


def resolve(conn, config_id: str) -> dict | None:
    """The stored configuration behind ``config_id``: {config_id, code_commit (first seen), files, env, env_keys}, or
    None when this database never recorded it. The id is re-verified against the stored contents."""
    if not _has_registry(conn):
        return None
    row = conn.execute("SELECT config_id, code_commit, env_keys_json, env_json, files_json, first_seen_at"
                       " FROM config_registry WHERE config_id=?", (config_id,)).fetchone()
    if row is None:
        return None
    files, env = json.loads(row[4]), json.loads(row[3])
    return {"config_id": row[0], "code_commit": row[1], "files": files, "env": env, "env_keys": json.loads(row[2]),
            "first_seen_at": row[5], "verified": config_id_of(files, env) == row[0]}
