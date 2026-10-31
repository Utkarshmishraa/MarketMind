"""Deterministic daily comparison of reference (Liquide) alerts with what MIA produced.

Pure functions: no model, no network, no writes to MIA. Output is evidence for a person. It never
claims the reference is right and MIA is wrong; it only says where they differ and how much data
supports the statement.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
POSITIVE = ("TARGET", "PROFIT", "BOOK")
NEGATIVE = ("STOP", "EXIT", "LOSS", "SL_")


def outcome_class(text: str | None) -> str:
    t = (text or "").upper()
    if any(k in t for k in POSITIVE):
        return "positive"
    if any(k in t for k in NEGATIVE):
        return "negative"
    return "other"


def _when(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


def _mia_outcome(idea: dict[str, Any]) -> str:
    classes = [outcome_class(e.get("type")) for e in idea.get("events") or [] if isinstance(e, dict)]
    classes.append(outcome_class(idea.get("status")))
    for wanted in ("positive", "negative"):
        if wanted in classes:
            return wanted
    return "other"


def _label(n: int) -> dict[str, str]:
    if n < 10:
        return {"label": "insufficient", "note": f"{n} reference alerts: too few to conclude anything"}
    if n < 30:
        return {"label": "low", "note": f"{n} reference alerts: results can swing on a few alerts"}
    if n < 100:
        return {"label": "moderate", "note": f"{n} reference alerts: indicative only"}
    return {"label": "reasonable", "note": f"{n} reference alerts: a usable sample, still not proof"}


def compare_session(session: date, reference: list[dict[str, Any]], mia_ideas: list[dict[str, Any]]) -> dict[str, Any]:
    ideas_by_symbol: dict[str, list[dict[str, Any]]] = {}
    for idea in mia_ideas:
        entry = _when(idea.get("entry_at"))
        if entry is None or entry.astimezone(IST).date() != session:
            continue
        symbol = str(idea.get("symbol") or "").upper()
        if symbol:
            ideas_by_symbol.setdefault(symbol, []).append(idea)

    ref_by_symbol: dict[str, list[dict[str, Any]]] = {}
    for alert in reference:
        ref_by_symbol.setdefault(str(alert["symbol"]).upper(), []).append(alert)

    rows: list[dict[str, Any]] = []
    for symbol in sorted(set(ref_by_symbol) | set(ideas_by_symbol)):
        refs, ideas = ref_by_symbol.get(symbol, []), ideas_by_symbol.get(symbol, [])
        row: dict[str, Any] = {"symbol": symbol, "reference_events": [a["event"] for a in refs],
                               "mia_ideas": len(ideas)}
        if refs and ideas:
            ref_out = {outcome_class(a["event"]) for a in refs} - {"other"}
            mia_out = _mia_outcome(ideas[0])
            row["verdict"] = "MATCHED"
            if len(ref_out) == 1 and mia_out != "other":
                row["outcome"] = "agree" if mia_out in ref_out else "disagree"
            else:
                row["outcome"] = "not_comparable"
            ref_times = [t for t in (_when(a.get("alert_at")) for a in refs) if t]
            mia_times = [t for t in (_when(i.get("entry_at")) for i in ideas) if t]
            if ref_times and mia_times:
                row["mia_minus_reference_minutes"] = round((min(mia_times) - min(ref_times)).total_seconds() / 60, 1)
        elif refs:
            row["verdict"] = "REFERENCE_ONLY"   # reference alerted, MIA had no idea that day
        else:
            row["verdict"] = "MIA_ONLY"          # not evidence of a fault: MIA may alert on more
        rows.append(row)

    matched = [r for r in rows if r["verdict"] == "MATCHED"]
    ref_symbols = [r for r in rows if r["verdict"] in {"MATCHED", "REFERENCE_ONLY"}]
    comparable = [r for r in matched if r["outcome"] in {"agree", "disagree"}]
    summary = {
        "reference_alerts": len(reference),
        "reference_symbols": len(ref_symbols),
        "matched": len(matched),
        "reference_only": sum(r["verdict"] == "REFERENCE_ONLY" for r in rows),
        "mia_only": sum(r["verdict"] == "MIA_ONLY" for r in rows),
        "outcome_agree": sum(r["outcome"] == "agree" for r in comparable),
        "outcome_disagree": sum(r["outcome"] == "disagree" for r in comparable),
        "coverage": round(len(matched) / len(ref_symbols), 3) if ref_symbols else None,
        "reliability": _label(len(reference)),
    }
    return {"session": session.isoformat(), "rows": rows, "summary": summary,
            "notes": [
                "A reference alert is another service's output, not ground truth.",
                "Trading parameters are never changed by this report; differences are for human review.",
            ]}


def store_report(conn: sqlite3.Connection, report: dict[str, Any], status: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO reference_reports(session, created_at, status, report_json) VALUES (?,?,?,?)",
            (report["session"], datetime.now(UTC).isoformat(), status, json.dumps(report, default=str)),
        )


def cumulative(conn: sqlite3.Connection) -> dict[str, Any]:
    """Totals over the latest report of each session: the evidence that grows day by day."""
    rows = conn.execute(
        """SELECT report_json FROM reference_reports r WHERE status='OK'
           AND id=(SELECT MAX(id) FROM reference_reports WHERE session=r.session AND status='OK')"""
    ).fetchall()
    total = {"sessions": 0, "reference_symbols": 0, "matched": 0, "outcome_agree": 0, "outcome_disagree": 0}
    n_alerts = 0
    for (blob,) in rows:
        s = json.loads(blob)["summary"]
        total["sessions"] += 1
        n_alerts += s["reference_alerts"]
        for key in ("reference_symbols", "matched", "outcome_agree", "outcome_disagree"):
            total[key] += s[key]
    total["coverage"] = round(total["matched"] / total["reference_symbols"], 3) if total["reference_symbols"] else None
    total["reference_alerts"] = n_alerts
    total["reliability"] = _label(n_alerts)
    return total
