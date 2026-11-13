"""Cash-equity tenure labels with the idea's stored thesis and time stop (T-3526, multi-leg platform Phase 1).

Intraday / swing / positional / investment from config/equity_tenure.yaml (ranges in sessions, UNCALIBRATED house
labels). A stock idea's tenure follows its time stop: lifecycle.time_limit_sessions (INTRADAY 1, FLASH and SHORT_TERM
from ideas.yaml), so today's FLASH ideas are swing and SHORT_TERM ideas positional; no second horizon map.
Investment is listed as unavailable while no fundamentals source exists (honest labels). The record is stamped on a
stock idea's NEW_IDEA event (``stamp``, called from the live save); a label, never a gate or an exit rule.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml

import shared.session
from config_cache import load_yaml
from ideas.ideas.lifecycle import Idea, time_limit_sessions

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "equity_tenure.yaml"
STAMP_KEY = "tenure"


def load_tenures(path: Path | None = None) -> list[dict]:
    """The tenure rows in order; [] when the file is missing or unreadable (no label is then stamped)."""
    try:
        data = load_yaml(path or CONFIG_PATH) or {}
    except (OSError, yaml.YAMLError):
        return []
    rows = data.get("tenures") if isinstance(data, dict) else None
    return [dict(r) for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []


def tenure_for(sessions: int, tenures: list[dict]) -> dict | None:
    """The first tenure whose [min_sessions, max_sessions] holds ``sessions`` (max None = open-ended)."""
    for row in tenures:
        low, high = row.get("min_sessions"), row.get("max_sessions")
        if isinstance(low, int) and sessions >= low and (high is None or (isinstance(high, int) and sessions <= high)):
            return row
    return None


def choices(tenures: list[dict]) -> list[dict]:
    """Every tenure with whether it is available and why not (investment: no fundamentals source)."""
    return [{"id": r["id"], "label": r.get("label") or r["id"], "available": bool(r.get("available")),
             "reason": None if r.get("available") else r.get("unavailable_reason")} for r in tenures]


def last_session(opened: date, sessions: int, closed=None, schedule=None) -> date:
    """The session whose close ends a plan of ``sessions`` sessions opened on ``opened`` (it counts as 1)."""
    day = opened
    for _ in range(max(0, sessions - 1)):
        day = shared.session.next_session(day, closed, schedule)
    return day


def record(idea: Idea, params: dict, tenures: list[dict], closed=None, schedule=None) -> dict | None:
    """{id, label, available, thesis, time_stop {sessions, exit_by_session, at}, choices} for a stock idea; None for
    any other kind, an unknown horizon or a time stop no tenure covers."""
    if idea.kind != "EQUITY":
        return None
    try:
        sessions = time_limit_sessions(idea.horizon, params)
    except (KeyError, TypeError, ValueError):
        return None
    row = tenure_for(sessions, tenures)
    if row is None:
        return None
    return {"id": row["id"], "label": row.get("label") or row["id"], "available": bool(row.get("available")),
            "status": "UNCALIBRATED", "horizon": idea.horizon,
            "thesis": idea.reasons[0] if idea.reasons else None,
            "time_stop": {"sessions": sessions,
                          "exit_by_session": last_session(idea.opened_session, sessions, closed, schedule).isoformat(),
                          "at": "session close"},
            "choices": choices(tenures)}


def stamp(ideas: list[Idea], params: dict, tenures: list[dict] | None = None, closed=None, schedule=None) -> int:
    """Stamp the tenure record on each stock idea's NEW_IDEA event (deterministic, so a re-derived idea carries the
    same record); returns how many were stamped."""
    rows = load_tenures() if tenures is None else tenures
    count = 0
    for idea in ideas:
        if not idea.events or idea.events[0].type != "NEW_IDEA":
            continue
        rec = record(idea, params, rows, closed, schedule)
        if rec is not None:
            idea.events[0].detail[STAMP_KEY] = rec
            count += 1
    return count
