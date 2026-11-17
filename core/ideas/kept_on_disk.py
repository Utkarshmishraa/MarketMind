"""DB audit 17 Nov 2026: built read answers kept on disk, so the first read after a restart is not a rebuild.

Live 16 Nov: GET /api/ideas/backtest/view/{tab} p50 114 ms but p95 12.3 s: every start emptied the kept parts (the
Backtest page summary, the register, My strategies, the equity curves), so the first read after each restart or deploy
waited for the whole build in Python. A built answer is now also written to one JSON file per name beside the ideas
database; a new process reads it back as its last good answer.

Rules:
* the file is a re-creatable copy of a derived answer, never a source of its own (deleting the folder costs one build);
* it is used only by the SAME build of the code (shared.observability.version: the commit, MARKETMIND_BUILD_SHA in
  Docker): after a deploy the answer's shape may differ, so the old file is ignored. With no known build nothing is
  read or written;
* only an answer that survives a JSON round trip unchanged is written (a tuple, a date or a set would come back as
  something else), so a read back answer is exactly the one built;
* an unreadable, other-build or other-key file is a rebuild, logged, never an error on the read.
Read only for trading: no order, no approval, no gate."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from ideas import clock as clk   # T-4064: on the engine path (the lane keeps its re-checks here): the one clock seam

_log = logging.getLogger(__name__)
SCHEMA = 1


def current_build() -> str | None:
    """The running code's commit, or None when it is not known (then nothing is kept on disk)."""
    from shared.observability import version
    return version._COMMIT


class DiskKept:
    """One folder of kept answers, one ``<name>.json`` each: {schema, build, key, saved_at (epoch s), value}."""

    def __init__(self, folder: "str | Path", build: str | None = None) -> None:
        self.folder = Path(folder)
        self.build = build if build is not None else current_build()
        self._lock = threading.Lock()

    def _path(self, name: str) -> Path:
        return self.folder / f"{name}.json"

    def load(self, name: str, key: Any = None) -> tuple[Any, float] | None:
        """(value, saved_at epoch seconds) of the kept answer of this build and ``key``, or None."""
        if not self.build:
            return None
        try:
            row = json.loads(self._path(name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            _log.warning("kept_on_disk_unreadable name=%s error=%s", name, type(exc).__name__)
            return None
        if not isinstance(row, dict) or row.get("schema") != SCHEMA or row.get("build") != self.build \
                or row.get("key") != key or not isinstance(row.get("saved_at"), (int, float)):
            return None
        return row.get("value"), float(row["saved_at"])

    def save(self, name: str, value: Any, key: Any = None, now: float | None = None) -> bool:
        """Keep ``value`` (atomic replace). False when there is no known build or the value is not plain JSON."""
        if not self.build:
            return False
        try:
            text = json.dumps({"schema": SCHEMA, "build": self.build, "key": key,
                               "saved_at": clk.epoch() if now is None else now, "value": value},
                              ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            back = json.loads(text)
            if back["value"] != value or back["key"] != key:
                _log.info("kept_on_disk_not_plain_json name=%s", name)
                return False
        except (TypeError, ValueError) as exc:
            _log.info("kept_on_disk_not_plain_json name=%s error=%s", name, type(exc).__name__)
            return False
        target = self._path(name)
        partial = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with self._lock:
                self.folder.mkdir(parents=True, exist_ok=True)
                partial.write_text(text, encoding="utf-8")
                os.replace(partial, target)
            return True
        except OSError as exc:
            _log.warning("kept_on_disk_not_saved name=%s error=%s", name, type(exc).__name__)
            partial.unlink(missing_ok=True)
            return False
