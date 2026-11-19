"""T-3765: the opportunity board's ranking and its record (slice: the pure ranking, the section split and the half-hourly
grade; the GET read and the two screens come after). Decision support only: it orders a display list, never alerts, gates,
approves or sizes anything (D-013), and a grade is the research library's label, not a promise.

Input: one candidate per (instrument, family) the caller already measured: its family ``grade`` (PROVEN / SMALL EDGE /
NOT TESTED / NO EDGE, ``shared.contracts.edge_grade``), its ``distance_pct`` to the trigger in price terms (how far the price is
from the level that fires the family, None when it cannot be read) and the plain words of the gate that fails
(``failing_gate``, None when nothing fails). Order: grade first (PROVEN, SMALL EDGE, then the unproven NOT TESTED, NO EDGE),
then the closer to its trigger, then the name. A NO EDGE row is never above a SMALL EDGE row and sits under "unproven".

``near``: a PROVEN or SMALL EDGE row within ``NEAR_PCT`` of its trigger. When no such row exists the board says so and points
to the silence card (why no alert) instead of ranking weak names as if they were chances.

Record: ``grade_snapshots`` takes the top-10 snapshots stored each half hour and the alerts of the session and says, per
snapshot and in total, how many ranked names alerted afterwards that session (the rank-quality line), with the names that
did not. Every number here is a count on recorded data; ``NEAR_PCT`` and ``TOP`` are UNCALIBRATED conventions.
"""
from __future__ import annotations

from shared.contracts.edge_grade import NO_EDGE, NOT_TESTED, PROVEN, SMALL_EDGE

LABEL = ("DECISION SUPPORT / UNCALIBRATED ORDER: names ranked by how well their rule family tested and how close the price is "
         "to its trigger; it never alerts, never approves and is not a forecast")
GRADE_ORDER = (PROVEN, SMALL_EDGE, NOT_TESTED, NO_EDGE)
RANKED = (PROVEN, SMALL_EDGE)       # the grades shown as chances; the rest sit under "unproven"
NEAR_PCT = 0.5                      # UNCALIBRATED: a verified family within half a percent of its trigger is near
TOP = 10
SILENCE_WORDS = "Nothing verified is near a trigger right now. The silence card says why no alert has come."


def _key(row: dict):
    grade = row.get("grade")
    rank = GRADE_ORDER.index(grade) if grade in GRADE_ORDER else GRADE_ORDER.index(NOT_TESTED)
    dist = row.get("distance_pct")
    return (rank, dist is None, abs(dist) if dist is not None else 0.0, str(row.get("name") or ""), str(row.get("family") or ""))


def rank(rows: list[dict]) -> dict:
    """The board: ``ranked`` (PROVEN / SMALL EDGE, best first), ``unproven`` (NOT TESTED then NO EDGE, shown grey), the
    ``near`` names and the silence pointer when none is near. Rows with no grade are NOT TESTED, never SMALL EDGE."""
    ordered = sorted(rows, key=_key)
    ranked = [{**r, "section": "ranked"} for r in ordered if r.get("grade") in RANKED]
    unproven = [{**r, "section": "unproven", "grade": r.get("grade") if r.get("grade") in GRADE_ORDER else NOT_TESTED}
                for r in ordered if r.get("grade") not in RANKED]
    near = [r["name"] for r in ranked if r.get("distance_pct") is not None and abs(r["distance_pct"]) <= NEAR_PCT]
    out = {"label": LABEL, "ranked": ranked, "unproven": unproven, "near": near, "silence": None}
    if not near:
        out["silence"] = SILENCE_WORDS
    return out


def why_not(row: dict) -> str | None:
    """The plain line for a name that almost qualifies: the failing gate and how far the price is, or None when nothing fails."""
    gate = row.get("failing_gate")
    if not gate:
        return None
    dist = row.get("distance_pct")
    return f"{gate}" + ("" if dist is None else f"; {abs(dist):.2f}% from its trigger")


def top_snapshot(board: dict, at: str, n: int = TOP) -> dict:
    """What a half-hourly store keeps: the time and the first ``n`` of the ranked rows, then the unproven (names and grades only)."""
    rows = [*board["ranked"], *board["unproven"]][:n]
    return {"at": at, "names": [{"name": r["name"], "family": r.get("family"), "grade": r.get("grade")} for r in rows]}


def grade_snapshots(snapshots: list[dict], alerts: list[dict]) -> dict:
    """``snapshots``: ``top_snapshot`` rows (``at`` ISO). ``alerts``: dicts with ``name``, ``at`` (ISO) and an optional
    ``outcome``. A ranked name counts as alerted when it alerted at or after the snapshot. -> per snapshot and in total how
    many alerted, the names that did not, and the rank-quality line."""
    per, ranked_total, hit_total = [], 0, 0
    for snap in snapshots:
        later = {a["name"]: a.get("outcome") for a in alerts if a["at"] >= snap["at"]}
        names = [r["name"] for r in snap["names"]]
        hit = [n for n in names if n in later]
        per.append({"at": snap["at"], "ranked": len(names), "alerted": len(hit), "not_alerted": [n for n in names if n not in later],
                    "outcomes": {n: later[n] for n in hit if later[n] is not None}})
        ranked_total += len(names)
        hit_total += len(hit)
    line = (f"{hit_total} of {ranked_total} ranked names alerted later the same session" if ranked_total
            else "no ranking stored yet")
    return {"label": LABEL, "snapshots": per, "ranked": ranked_total, "alerted": hit_total, "line": line}
