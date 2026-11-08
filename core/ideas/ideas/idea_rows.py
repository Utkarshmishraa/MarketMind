"""Shared helpers over stored idea rows: a stored row as an engine ``Idea`` and the bar length an idea is decided on."""
from __future__ import annotations

from dataclasses import fields
from datetime import date, datetime

from ideas.ideas.lifecycle import STAGED_FAMILIES, Idea, IdeaEvent

ENTRY_PENDING_STATUSES = frozenset({"APPROACHING", "WATCH", "WATCH_ONLY", "PENDING"})   # an idea still waiting for its entry


def bar_minutes(family: str | None, kind: str | None) -> int:
    """Length of the bar an entry event of this family is decided on: the index option families use 1-minute bars, the
    stock option families 5-minute and the equity families 15-minute bars."""
    if family in STAGED_FAMILIES:
        return 1
    return 5 if kind == "OPTION" else 15


def idea_from_stored(data: dict) -> Idea:
    """A stored idea (``IdeaStore.ideas`` dict) as an engine ``Idea``, so the notification budget and duplicate
    silencing see the whole day, not only the symbols this pass re-simulated."""
    names = {f.name for f in fields(Idea)}
    skip = {"events", "silent_events", "opened_session", "entry_at"}
    events = [IdeaEvent(e["event_id"], data["idea_id"], e["type"], datetime.fromisoformat(e["at"]), e["price"],
                        e.get("detail") or {}) for e in data.get("events") or []]
    return Idea(**{k: v for k, v in data.items() if k in names and k not in skip},
                opened_session=date.fromisoformat(data["opened_session"]),
                entry_at=datetime.fromisoformat(data["entry_at"]), events=events,
                silent_events=set(data.get("silent_events") or []))
