"""One small file per nightly research result, the contract between the jobs container (writer) and the ideas service (reader).

The after-close jobs ``time_profile``, ``day_state`` and ``coverage`` (backtest.tools.research_night) write what they measured
as one labelled JSON file under the backtest data root (``backtest/night/<name>.json``); the ideas service reads it here and
never imports the backtest package (T-3004, T-3377). A file is written whole and atomically (temp file, then replace); the
reader fails closed: no file, an unreadable file or another schema is ``None``, never a guess. Every body carries its own
``label`` (RESEARCH / UNCALIBRATED) and ``built_at``. Information only: nothing read from here gates, approves or sizes anything.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from config_cache import memo_by_stat
from shared.contracts.backtest_lookup import data_root

SCHEMA = 1
TIME_PROFILE, DAY_STATE, COVERAGE = "time_profile", "day_state", "coverage"   # the three results' names (one list)
FOLDER = Path("backtest") / "night"


def path_of(name: str, root: Path | str | None = None) -> Path:
    return Path(root if root is not None else data_root()) / FOLDER / f"{name}.json"


def write(name: str, body: dict, root: Path | str | None = None, now: datetime | None = None) -> Path:
    """Store ``body`` as the newest result of ``name`` (whole file, atomic replace); returns the file."""
    target = path_of(name, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    record = {**body, "schema": SCHEMA, "name": name, "built_at": stamp}
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, target)
    return target


def read(name: str, root: Path | str | None = None) -> dict | None:
    """The newest stored result of ``name``, or None (none yet, unreadable, another schema). Parsed once per file state."""
    path = path_of(name, root)
    if not path.is_file():
        return None

    def parse() -> dict | None:
        try:
            record = json.loads(path.read_bytes())
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) and record.get("schema") == SCHEMA else None
    return memo_by_stat(f"night_results|{path}", [path], parse)
