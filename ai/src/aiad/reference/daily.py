"""The daily job: compare yesterday's/today's reference alerts with MIA and record the result.

Safe to run any number of times and at any hour. Every failure ends as a recorded status, never a
crash: no reference alerts, MIA down, MIA returning a bad shape, or a locked database.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from aiad.intelligence.connectors.mia import ConnectorError, MiaConnector
from aiad.reference import compare, ledger


def run_daily(conn: sqlite3.Connection, session: date, connector: MiaConnector | None) -> dict[str, Any]:
    reference = ledger.alerts_for(conn, session)
    if not reference:
        report = {"session": session.isoformat(), "rows": [], "summary": None,
                  "notes": ["No reference alerts were recorded for this session."]}
        compare.store_report(conn, report, "NO_REFERENCE")
        return {"status": "NO_REFERENCE", "report": report, "cumulative": compare.cumulative(conn)}
    if connector is None:
        report = {"session": session.isoformat(), "rows": [], "summary": None,
                  "notes": ["ideas service address is not usable."]}
        compare.store_report(conn, report, "MIA_UNAVAILABLE")
        return {"status": "MIA_UNAVAILABLE", "report": report, "cumulative": compare.cumulative(conn)}
    try:
        # The session's own ideas (MIA-T-103) plus the latest ones (exits of ideas opened earlier).
        merged = {i.get("idea_id"): i for i in connector.ideas("live")}
        merged.update({i.get("idea_id"): i for i in connector.ideas("live", session=session.isoformat())})
        ideas = list(merged.values())
    except ConnectorError as exc:
        report = {"session": session.isoformat(), "rows": [], "summary": None,
                  "notes": [f"The ideas service could not provide ideas: {exc}"]}
        compare.store_report(conn, report, "MIA_UNAVAILABLE")
        return {"status": "MIA_UNAVAILABLE", "report": report, "cumulative": compare.cumulative(conn)}
    report = compare.compare_session(session, reference, ideas)
    report["mia_ideas_pulled"] = len(ideas)
    if not ideas:
        report["notes"].append(
            "The live idea store returned no ideas, so every reference alert shows as reference-only. "
            "That reflects the stored ideas, not a measured miss."
        )
    compare.store_report(conn, report, "OK")
    return {"status": "OK", "report": report, "cumulative": compare.cumulative(conn)}
