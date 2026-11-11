"""The paper priority list as the ideas service reads it (owner 12 Nov 2026: a setup that works on paper gets its alerts
on the Desk first and always rung). PAPER / SIMULATED, decision support only.

The night writes the list (backtest.research.priority, rule in config/alerts.yaml ``priority_list``) as ``priority.json``
in the scorecard folder ($MIA_SCORECARD_DIR). Here it is only read: {family: entry} with each entry's label ("Priority:
small edge on paper" / "Priority: proven on paper") and its evidence line. A missing, unreadable, foreign or expired list
(today after its ``valid_until``) lists nothing: priority is earned again each night, never assumed.

Priority orders and labels an alert and makes it ring; it never raises an alert, passes a quality check, approves or
sizes anything (the gates stay fail closed). The ideas service does not import the research package: it reads the file.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

SCORECARD_ENV = "MIA_SCORECARD_DIR"   # = backtest.research.scorecard.SCORECARD_ENV
FILE_NAME = "priority.json"           # = backtest.research.priority.FILE_NAME
SCHEMA = "paper_priority/1"
_log = logging.getLogger(__name__)
_cache: dict = {"key": None, "body": None}


def folder() -> Path | None:
    named = os.getenv(SCORECARD_ENV, "").strip()
    return Path(named) if named else None


def _body(path: Path) -> dict | None:
    """The file's body, read again only when its size or time changed."""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _log.warning("priority_list_unreadable", exc_info=True)
            body = None
        _cache.update(key=key, body=body)
    return _cache["body"]


def listed(body: dict | None, today: str) -> dict[str, dict]:
    """{family: {label, grade, evidence}} of a list body that counts on ``today`` (YYYY-MM-DD). Pure."""
    if not isinstance(body, dict) or body.get("schema") != SCHEMA:
        return {}
    until = str(body.get("valid_until") or "")
    if not until or today > until:
        return {}
    out = {}
    for e in body.get("listed") or []:
        if isinstance(e, dict) and e.get("family") and e.get("label"):
            out[str(e["family"])] = {"label": str(e["label"]), "grade": e.get("grade"),
                                     "evidence": str(e.get("evidence") or "")}
    return out


def current(today: str, base: Path | None = None) -> dict[str, dict]:
    """Today's list from the scorecard folder ({} when there is none that counts)."""
    base = folder() if base is None else base
    return listed(_body(base / FILE_NAME), today) if base is not None else {}


def family_of(item: dict | None) -> str | None:
    """The idea family of a Desk queue item (its payload's, else its own)."""
    if not isinstance(item, dict):
        return None
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    return pay.get("family") or item.get("family")


def entry_for(item: dict | None, priority: dict[str, dict] | None) -> dict | None:
    """The list entry of the item's family, None when it is not listed. Pure."""
    family = family_of(item)
    return (priority or {}).get(family) if family else None
