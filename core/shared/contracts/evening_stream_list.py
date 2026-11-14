"""The evening stream list (owner, 7 Nov 2026): the stocks without options the next session's stream should carry.

The one contract between its writer (the after-close job ideas/evening_stream_list.py) and its readers (the collector at
start, ideas for Tomorrow's watchlist), a JSON file on the shared data volume. Standard library only: the collector's own
image holds only its import closure. Decision support only: a list of names to record, never an order.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from shared.data_dirs import BACKTEST_DATA_DIR

SCHEMA = "evening_stream_list/1"
RELATIVE_PATH = Path("universe") / "evening_stream_list.json"


def data_dir() -> Path:
    """The shared data volume as ideas and jobs see it (the collector passes its own ``replay`` folder)."""
    return Path(os.getenv("MIA_BACKTEST_DATA_DIR") or BACKTEST_DATA_DIR)


def write(data_dir: Path, body: dict) -> Path:
    """Whole file or nothing: a reader at any moment sees the old list or the new one."""
    path = Path(data_dir) / RELATIVE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps({**body, "schema": SCHEMA}, sort_keys=True), encoding="utf-8")
    os.replace(temp, path)
    return path


def read(data_dir: Path) -> dict | None:
    """The stored list, or None when there is none. Raises on an unreadable file (OSError, ValueError)."""
    path = Path(data_dir) / RELATIVE_PATH
    if not path.is_file():
        return None
    body = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(body, dict) or body.get("schema") != SCHEMA or not isinstance(body.get("names"), list):
        raise ValueError(f"{RELATIVE_PATH} is not a {SCHEMA} list")
    return body


def names_for(data_dir: Path, day: date) -> tuple[list[str], str]:
    """(symbols in priority order, "") when a list was made for exactly ``day``, else ([], why not). Never raises for a
    missing, broken or stale file: the caller falls back."""
    try:
        body = read(data_dir)
    except (OSError, ValueError) as exc:
        return [], f"unreadable ({type(exc).__name__})"
    if body is None:
        return [], "missing"
    if body.get("target_session") != day.isoformat():
        return [], f"stale (made for {body.get('target_session')}, wanted for {day.isoformat()})"
    names = [str(n["symbol"]) for n in body["names"] if isinstance(n, dict) and n.get("symbol")]
    return (names, "") if names else ([], "empty")
