"""T-3495 (owner 13 Nov 2026: "ai should go down with stack; only up when required or used"): the AI service and the
local model runtime (Ollama) are not kept running for nothing. When the ideas service asks the AI for text (an idea
review, a decision explanation, a Desk answer: ideas.aiad_text), it leaves ONE small file for the host watchdog,
``ai-demand.json`` in MARKETMIND_RESTART_REQUESTS_DIR (the folder of the T-1519 restart request, the one folder ideas
writes for the watchdog): ``{"schema": "mm.ai_demand.v1", "at": <ISO time>}``. The watchdog (deploy/docker/rest_cycle.py
ai_demand_step) reads it as untrusted data: a fresh demand while ai is not running starts ai and Ollama; ai it started
stops again after AI_IDLE_STOP_MINUTES (deploy/ops.conf) without a newer demand.

Written at most once per WRITE_EVERY_S per process (a busy Desk asks many times a minute); a failure to write never
fails the AI request (the answer then says the AI is off, as before).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

from ideas import clock as clk

SCHEMA = "mm.ai_demand.v1"
DEMAND_FILE = "ai-demand.json"
WRITE_EVERY_S = 60   # the watchdog runs every minute: a fresher mark changes nothing
_lock = threading.Lock()
_last_write: list[float] = []   # monotonic time of this process's last write
_log = logging.getLogger(__name__)


def requests_dir() -> Path | None:
    raw = os.getenv("MARKETMIND_RESTART_REQUESTS_DIR", "").strip()
    return Path(raw) if raw else None


def note(folder: Path | None = None, *, monotonic=time.monotonic, now=clk.now) -> bool:
    """Mark that the AI was asked for now. True when the file was written by this call."""
    folder = folder if folder is not None else requests_dir()
    if folder is None:
        return False
    with _lock:
        tick = monotonic()
        if _last_write and tick - _last_write[0] < WRITE_EVERY_S:
            return False
        _last_write[:] = [tick]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / DEMAND_FILE
        tmp = target.with_name(f".{DEMAND_FILE}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"schema": SCHEMA, "at": now().isoformat()}), encoding="utf-8")
        os.replace(tmp, target)   # whole file or none: the watchdog never reads half a mark
    except OSError as exc:
        _log.warning("ai_demand_not_written reason=%s", type(exc).__name__)
        return False
    return True


def reset() -> None:
    """Tests: forget this process's last write."""
    with _lock:
        _last_write.clear()
