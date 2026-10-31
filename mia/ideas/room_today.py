"""T-2509 F2 (owner decision 31 Oct 2026: "ADD a warning-only personal daily-loss limit"): "Room today", the Desk's one
advisory fact about today's losses against the trader's OWN daily-loss limit.

D-006: personal limits are advisory, never gates. Nothing here blocks, gates, sizes, suppresses an alert or changes an
approval; no gate, alert or approval module imports it (tests/test_t2509_room_today.py). It turns amber (NEAR) near
the limit and red (OVER) past it, on the Desk only.

The one setting: ``config/guardrails.yaml day_loss_rupees`` (settings registry ``limits.day_loss_rupees``, source "owner
setting 31 Oct 2026"), default null = NO_LIMIT. The owner sets it from System > Every setting like the alerts-per-day
cap: the newest ``ui_prefs`` row ``day_loss_rupees`` (shared by every device) wins over the file's default.

Used = today's worst-case day loss from the risk-day block (shared.contracts.daily_budget.day_facts ``used``: the
realised net after charges plus each open leg's loss at its current stop). NEAR once ``used`` reaches ``warn_at`` =
the limit less NEAR_SHARE of it (the room left is at or under a quarter of the limit), OVER at or past the limit.
UNKNOWN when today's loss cannot be read (never shown as room left).
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any

PREF = "day_loss_rupees"
# Presentation threshold of the amber state (no market value): the room left is at or under this share of the limit.
NEAR_SHARE = 0.25
SOURCE = ("owner setting 31 Oct 2026 (T-2509): your own daily-loss limit, warning only (D-006); "
          "config/guardrails.yaml day_loss_rupees, set in System > Every setting")
OK, NEAR, OVER, NO_LIMIT, UNKNOWN = "OK", "NEAR", "OVER", "NO_LIMIT", "UNKNOWN"
MAX_RUPEES = 10_000_000.0   # an input bound (a typo guard), not a trading value


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _limit_value(value: Any) -> float | None:
    number = _num(value)
    return number if number is not None and number > 0 else None


def file_default() -> float | None:
    from ideas import guardrails
    return _limit_value(guardrails.load().get(PREF))


def read_limit(repo) -> dict:
    """{value, set_at, source}: the owner's newest setting, else the file default (null = no limit). An unreadable
    store falls back to the file default, said in ``source``."""
    default = file_default()
    out = {"value": default, "set_at": None, "source": "config/guardrails.yaml"}
    if repo is None:
        return out
    try:
        with repo.connect() as c:
            row = c.execute("SELECT value, set_at, source FROM ui_prefs WHERE pref=? ORDER BY id DESC LIMIT 1",
                            (PREF,)).fetchone()
    except Exception as exc:  # noqa: BLE001 - the advisory limit falls back to the file; nothing depends on it
        return {**out, "source": f"config/guardrails.yaml (your setting could not be read: {type(exc).__name__})"}
    if row is None:
        return out
    try:
        stored = json.loads(row["value"])
    except (TypeError, ValueError):
        return out
    return {"value": _limit_value(stored), "set_at": row["set_at"], "source": row["source"] or "System"}


def set_limit(repo, value: Any, source: str = "System") -> dict:
    """Store the owner's limit (rupees > 0, or null / "" / 0 for no limit). Raises ValueError on anything else."""
    if value in (None, "", 0, "off"):
        stored = None
    else:
        try:
            stored = float(value)
        except (TypeError, ValueError):
            raise ValueError("value must be rupees (a number) or null for no limit") from None
        if not math.isfinite(stored) or not 0 < stored <= MAX_RUPEES:
            raise ValueError(f"value must be more than 0 and at most {MAX_RUPEES:,.0f} rupees, or null for no limit")
        stored = round(stored, 2)
    with repo.connect() as c:
        c.execute("INSERT INTO ui_prefs (pref, value, set_at, source) VALUES (?, ?, ?, ?)",
                  (PREF, json.dumps(stored), datetime.now(timezone.utc).isoformat(), str(source or "System")[:40]))
    return read_limit(repo)


def room(limit: dict, day: dict, pattern: dict | None) -> dict:
    """The served ``room_today`` block, in rupees: {limit, used, left, losses_in_a_row, warn_at, state, source, ...}
    (the names the Desk reader lib/room-today.js already reads). ``day`` = the risk-day day block (``used`` or
    ``unavailable.used``); ``pattern`` = guardrails.day_pattern (``facts.losses_in_a_row``)."""
    value = _limit_value((limit or {}).get("value"))
    used = _num((day or {}).get("used"))
    facts = ((pattern or {}).get("facts") or {}) if isinstance(pattern, dict) else {}
    streak = facts.get("losses_in_a_row") if isinstance(facts.get("losses_in_a_row"), int) else None
    out = {"limit": value, "used": used, "left": None, "losses_in_a_row": streak,
           "warn_at": None, "state": NO_LIMIT, "source": SOURCE, "set_at": (limit or {}).get("set_at"),
           "enforcement": "ADVISORY", "blocking": False, "reason": None}
    if value is None:
        return out
    out["warn_at"] = round(value * (1 - NEAR_SHARE), 2)
    if used is None:
        out["state"] = UNKNOWN
        out["reason"] = ((day or {}).get("unavailable") or {}).get("used") or "today's loss could not be read"
        return out
    out["left"] = round(value - used, 2)
    out["state"] = OVER if used >= value else NEAR if used >= out["warn_at"] else OK
    return out
