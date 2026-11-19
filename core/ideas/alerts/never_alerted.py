"""T-4012 item 4 (19 Nov 2026 scorecard: 28 action-tier STOP_HIT alerts on 15-16 Oct belonged to ideas that never had an
entry alert: exit news for something the owner was never offered): a stop hit of an IDEA is only a plain stop alert when
an entry alert went out for that idea. When none ever did, the alert says so in its title and detail ("never alerted: no
entry alert was sent for this idea"), so it is never read as the end of a trade the owner was told to take.

Reads the alerts table (an entry alert of the idea: NEW_IDEA / IDEA / ACTIVATED / READY_TO_TAKE, any session). Pure apart
from that one read. A position's own stop (the Tracker's: no idea id on the fact) is never touched.
"""
from __future__ import annotations

import sqlite3
from dataclasses import replace

from ideas.alerts.model import Fact
from shared.contracts.event_kinds import STOP_HIT_KINDS

ENTRY_ALERTS = ("IDEA", "NEW_IDEA", "ACTIVATED", "READY_TO_TAKE")
WORDS = "never alerted: no entry alert was sent for this idea"


def had_entry_alert(conn: sqlite3.Connection, idea_id: str) -> bool:
    marks = ",".join("?" * len(ENTRY_ALERTS))
    try:
        return conn.execute(f"SELECT 1 FROM alerts WHERE idea_id=? AND kind IN ({marks}) LIMIT 1",
                            (idea_id, *ENTRY_ALERTS)).fetchone() is not None
    except sqlite3.Error:   # no alerts table: nothing is known, nothing is said
        return True


def note(conn: sqlite3.Connection, fact: Fact) -> Fact:
    """``fact`` with the never-alerted words when it is the stop hit of an idea that had no entry alert."""
    if fact.kind not in STOP_HIT_KINDS or not fact.idea_id or fact.entry or fact.detail.get("never_alerted"):
        return fact
    if str(fact.category or "") in ("TRADE", "PERSONAL_TRADE") or had_entry_alert(conn, str(fact.idea_id)):
        return fact
    title = f"{fact.title} ({WORDS})" if fact.title else WORDS.capitalize()
    return replace(fact, title=title, detail={**fact.detail, "never_alerted": WORDS})
