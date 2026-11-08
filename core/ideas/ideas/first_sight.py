"""Bar close -> first saved, for every first-sight event of a session's ideas (alert review 6 Nov 2026, finding 9), routed
to the Desk or not. The Desk latency cannot see the worst lateness: an entry too late to offer leaves its entry group as
ENTRY_MISSED, so failing closed improved the number (6 Nov: 92.9 % within target against 77.8 % here).
"""
from __future__ import annotations

import sqlite3

FIRST_SIGHT_ENTRY_TYPES = ("IDEA", "NEW_IDEA")
FIRST_SIGHT_NOTICE_TYPES = ("WATCHLIST", "APPROACHING")


def first_sight_rows(conn: sqlite3.Connection, session: str, mode: str) -> list[dict]:
    """Every first-sight event of the session's ideas with its bar close and detection time, in the row shape
    ``inbox.latency_summary`` reads, whether or not it reached the inbox. An event re-simulated into a live day (T-365
    provenance) is not a detection and is left out."""
    types = (*FIRST_SIGHT_ENTRY_TYPES, *FIRST_SIGHT_NOTICE_TYPES)
    rows = conn.execute(
        "SELECT e.event_id, e.type AS event_type, e.bar_time AS event_at, e.detected_at AS received_at, i.symbol,"
        " i.family, i.kind FROM idea_events e JOIN ideas i ON i.idea_id = e.idea_id WHERE i.opened_session = ?"
        f" AND i.mode = ? AND e.provenance IS NULL AND e.detected_at IS NOT NULL AND e.type IN ({','.join('?' * len(types))})",
        (session, mode, *types)).fetchall()
    return [{**dict(r), "category": "STOCK_IDEA" if r["kind"] == "EQUITY" else "OPTION_IDEA"} for r in rows]


def first_sight_latency(rows: list[dict], target_s: float, worst: int = 5) -> dict:
    """Pure: ``inbox.latency_summary`` (one formula) over ``first_sight_rows``, plus the entry events per idea family (6
    Nov: STAGED_BREAKOUT p90 65 s, STAGED_BREAKDOWN p90 2 h). ``groups.entry`` is the figure to read beside the Desk's."""
    from ideas.inbox import latency_summary
    out = latency_summary(rows, target_s, worst)
    out["reference"] = "idea_events.detected_at - bar close, every first-sight event, shown on the Desk or not"
    entries = [r for r in rows if r["event_type"] in FIRST_SIGHT_ENTRY_TYPES]
    out["entry_by_family"] = {family: latency_summary([r for r in entries if r.get("family") == family], target_s)["all"]
                              for family in sorted({str(r.get("family")) for r in entries})}
    return out
