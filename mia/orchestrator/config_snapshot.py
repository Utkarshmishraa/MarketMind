"""T-289 / ADR-11: remember which configuration a trading session started with, and say when it changes.

At the first check of a session (the IST trading date) a hash and a copy of mia/config/*.yaml go into the
orchestrator DB (`config_snapshots`, idempotent, never deleted). A later check whose hash differs records a new row
and emits one CONFIG_CHANGED_MID_SESSION event (once per distinct change). Read-only: nothing here changes a
setting or a decision. Checks are throttled (MIA_CONFIG_SNAPSHOT_CHECK_SECONDS, default 30).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
from orchestrator.clock import IST
EVENT = "CONFIG_CHANGED_MID_SESSION"

SCHEMA = """
CREATE TABLE IF NOT EXISTS config_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_date TEXT NOT NULL, captured_at TEXT NOT NULL, sha256 TEXT NOT NULL,
    kind TEXT NOT NULL, files_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS config_snapshots_session ON config_snapshots(session_date, snapshot_id);
"""


def read_config(config_dir: Path = CONFIG_DIR) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(config_dir.glob("*.yaml"))}


def digest(files: dict[str, str]) -> str:
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode() + b"\0" + files[name].encode("utf-8") + b"\0")
    return h.hexdigest()


class ConfigSnapshot:
    def __init__(self, connect, emit=None, config_dir: Path = CONFIG_DIR, clock=None, throttle_seconds: float | None = None):
        self._connect, self._emit, self._dir = connect, emit, Path(config_dir)
        self._clock = clock or (lambda: datetime.now(IST))
        self._throttle = throttle_seconds if throttle_seconds is not None else float(
            os.getenv("MIA_CONFIG_SNAPSHOT_CHECK_SECONDS", "30") or 30)
        self._last_check = -1e18
        self._ready = False

    def _ensure(self, conn) -> None:
        if not self._ready:
            conn.executescript(SCHEMA)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(config_snapshots)")}
            for name in ("config_id", "code_commit", "env_json"):   # T-365: the same id stamped on every record
                if name not in columns:
                    conn.execute(f"ALTER TABLE config_snapshots ADD COLUMN {name} TEXT")
            self._ready = True

    def check(self, force: bool = False) -> str | None:
        """Returns 'BASELINE', 'CHANGED' or None. Never raises: a snapshot failure must not stop a decision cycle."""
        now = time.monotonic()
        if not force and now - self._last_check < self._throttle:
            return None
        self._last_check = now
        try:
            files = read_config(self._dir)
            sha = digest(files)
            from market_observability import provenance
            from orchestrator import clock as clk
            effective = provenance.effective_config(self._dir)
            moment = self._clock()
            session = moment.astimezone(IST).date().isoformat()
            with self._connect() as conn:
                self._ensure(conn)
                row = conn.execute("SELECT sha256 FROM config_snapshots WHERE session_date=? ORDER BY snapshot_id DESC LIMIT 1",
                                   (session,)).fetchone()
                provenance.record_in(conn, effective, clk.now())   # T-365: files + env behind the config_id
                if row is not None and row[0] == sha:
                    return None
                kind = "BASELINE" if row is None else "CHANGED"
                old = {}
                if row is not None:
                    prev = conn.execute("SELECT files_json FROM config_snapshots WHERE sha256=? ORDER BY snapshot_id LIMIT 1",
                                        (row[0],)).fetchone()
                    old = json.loads(prev[0]) if prev else {}
                conn.execute("INSERT INTO config_snapshots (session_date, captured_at, sha256, kind, files_json, config_id,"
                             " code_commit, env_json) VALUES (?,?,?,?,?,?,?,?)",
                             (session, moment.astimezone(timezone.utc).isoformat(), sha, kind, json.dumps(files, sort_keys=True),
                              effective["config_id"], provenance.code_commit(), json.dumps(effective["env"], sort_keys=True)))
            if kind == "CHANGED" and self._emit:
                changed = sorted(n for n in set(old) | set(files) if old.get(n) != files.get(n))
                self._emit(EVENT, level="WARNING", session_date=session, previous_sha256=row[0], sha256=sha,
                           changed_files=changed)
            return kind
        except Exception:  # noqa: BLE001 - read-only safeguard, see docstring
            return None
