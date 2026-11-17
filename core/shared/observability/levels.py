"""T-3807 (owner 17 Nov 2026: "more informative logs all across services ... (info, warn, alert) levels"): the three
levels the owner reads, decided in ONE place for every service's console line, the central store and the Logs page.

    INFO   normal work (started, ready, a cycle's summary, a state change)
    WARN   something is degraded; the service carries on and the line says how (retry, last good copy, waits)
    ALERT  the owner must do something; the line says what

The Python levels stay as they are in the code and in the stored rows (the incident and error counts read them); this
maps them: DEBUG / INFO -> INFO, WARNING -> WARN, ERROR -> WARN unless the record names an owner action, CRITICAL ->
ALERT. A WARNING or ERROR record names an owner action with the field ``owner_action`` (``alert()`` below); an event of
``ALERT_EVENTS`` (the existing lines that already tell the owner to act, e.g. the collector's INFO event
kite_session_invalid) is ALERT at any level.
"""
from __future__ import annotations

import logging

INFO, WARN, ALERT = "INFO", "WARN", "ALERT"
OWNER_LEVELS = (INFO, WARN, ALERT)
_RANK = {INFO: 0, WARN: 1, ALERT: 2}

# Existing events whose line already asks the owner to act (their wording says what to do).
ALERT_EVENTS = frozenset({"kite_session_invalid"})


def owner_level(level: str | int | None, *, event: str | None = None, fields: dict | None = None) -> str:
    """INFO / WARN / ALERT for a Python level name or number plus the record's event and fields."""
    if isinstance(level, int):
        number = level
    else:
        name = str(level or "INFO").strip().upper()
        name = {"WARN": "WARNING", "FATAL": "CRITICAL", "CRIT": "CRITICAL"}.get(name, name)
        if name == ALERT:   # already the owner level (INFO and WARN map like the Python names below)
            return ALERT
        found = logging.getLevelName(name)
        number = found if isinstance(found, int) else logging.INFO
    fields = fields or {}
    # an INCIDENT severity (a batch job that failed past its window: jobs.runner) is the owner's to look at
    needs_owner = fields.get("owner_action") or str(fields.get("severity") or "").upper() == "INCIDENT"
    if number >= logging.CRITICAL or event in ALERT_EVENTS or (number >= logging.WARNING and needs_owner):
        return ALERT
    if number >= logging.WARNING:
        return WARN
    return INFO


def at_least(level: str, minimum: str | None) -> bool:
    """True when the owner level ``level`` is ``minimum`` or above (None = everything)."""
    return minimum is None or _RANK.get(level, 0) >= _RANK.get(minimum, 0)


def alert(logger: logging.Logger, event: str, action: str, **fields) -> None:
    """Log ``event`` as an ALERT: something the owner must do, with ``action`` in plain words (what to do). Recorded at
    ERROR with the field ``owner_action``, so the console, the central store and the Logs page all show ALERT."""
    logger.error(event, extra={"log_event": event, "log_fields": {**fields, "owner_action": action}})
