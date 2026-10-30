#!/usr/bin/env python3
"""The one way an automatic check files a board ticket (T-2123; the dev perf capture's helpers, T-1661, moved here so the
nightly full-suite report reuses them instead of copying them). Standard library only; loaded by file path.

* open_ticket(root, key): the open ticket whose title is `key` or starts with `key + ' '` (docs/board.json, read only)
* run_tasks(root, args): `python -X utf8 scripts/tasks.py --root <root> ...` (exit code, output) - the task database is
  the one board (owner 17 Oct); the board files it changes are left uncommitted for the lead.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

CLOSED = ("DONE", "SUPERSEDED", "DEFERRED")
# T-2359 (owner 30 Oct: every ticket has a priority): a ticket created with a "P2 · " prefix, or re-prioritised by the
# lead, is still the same key
PRIORITY = re.compile(r"^P[0-3] · ")


def _read_json(path: Path) -> dict:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        return body if isinstance(body, dict) else {}
    except (OSError, ValueError):
        return {}


def open_ticket(root: Path, key: str) -> str | None:
    """The open board ticket for a key (title == key or starts with key + ' '), from docs/board.json (read only)."""
    body = _read_json(root / "docs" / "board.json")
    for element in body.get("elements") or []:
        item = element.get("item") if isinstance(element, dict) else None
        if not item:
            continue
        title = PRIORITY.sub("", str(item.get("title", "")))
        status = str(item.get("status", "")).upper()
        if (title == key or title.startswith(key + " ")) and not status.startswith(CLOSED):
            return item.get("id")
    return None


def run_tasks(root: Path, args: list[str]) -> tuple[int, str]:
    """`python -X utf8 scripts/tasks.py --root <root> ...` in the checkout; (exit code, output)."""
    try:
        out = subprocess.run([sys.executable, "-X", "utf8", str(root / "scripts" / "tasks.py"), "--root", str(root), *args],
                             cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=120,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))   # T-1691: no console flash
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    return out.returncode, (out.stdout + out.stderr).strip()
