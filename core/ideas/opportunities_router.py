"""T-3765 (wiring slice): GET /api/ideas/opportunities, the opportunity board the Ideas page and Home draw.

Candidates are the Next up scanner's shortlist (ideas/ideas/next_up.py: the F&O stocks nearest a watch level, from memory,
nothing is read for this), each graded by its idea family's evidence grade (the Backtest page's one grader,
backtest_view_parts.family_grade; STAGED_BREAKOUT on the CE side, STAGED_BREAKDOWN on the PE side, the lane's own family names)
and ordered by ``ideas.opportunities.rank`` (grade first, then the distance to the trigger). Display only: it never alerts,
gates, approves or sizes anything. Scope is said on screen: the scanner's list, not every instrument. Off-market (no scan
yet) the board is empty and says so; a grade source that cannot be read leaves every name NOT TESTED and says so.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from fastapi import APIRouter

from ideas import opportunities as op, unusual_bars
from ideas.ideas.option_lane.watch import INDEX_FAMILY
from shared.contracts.edge_grade import NOT_TESTED

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

GRADE_TTL_S = 300.0   # the family grades change when the nightly run lands: re-read at most every 5 minutes
SCOPE = "The scanner's list of F&O stocks nearest a watch level (not every instrument)"
NONE_NOTE = "Built from the scanner's 5-minute closes of a trading session; nothing is ranked before its first scan."
GATE_UNPROVEN = "its rule family has not shown an edge ({grade})"
GATE_FAR = "price is not yet near its trigger"
SHAPE_WINDOWS = {"session": "Since yesterday's close", "fifteen_minutes": "Last 15 minutes"}   # T-3767: the day-shape line's two windows


def grade_map(families: dict | None) -> dict[tuple[str, str], str]:
    """{(family, side): grade word} of the Backtest page's Families rows (the long-run rows; a recent-only row never
    stands in for a long-run grade)."""
    out: dict[tuple[str, str], str] = {}
    for row in (families or {}).get("rows") or []:
        grade = ((row.get("grade") or {}).get("grade"))
        if row.get("kind") == "LONG_RUN" and grade:
            out[(str(row.get("family")), str(row.get("side")))] = grade
    return out


def strength_words(pick: dict) -> str | None:
    """T-3767: how the name moved against its own sector, in points, since yesterday's close and over the last 15 minutes (None when
    the sector has too few scanned names to be a measure)."""
    parts = [f"{pick[k]:+.2f} points {w}" for k, w in (("rs_vs_sector", "against its sector since yesterday's close"),
                                                         ("rs15_vs_sector", "over the last 15 minutes")) if pick.get(k) is not None]
    return "; ".join(parts) or None


def candidates(shortlist: list[dict], grades: dict[tuple[str, str], str]) -> list[dict]:
    """One ranking row per scanner pick: its family's grade (NOT TESTED when no row grades it), the distance to the trigger
    and, for a name that is not a chance yet, the plain reason."""
    rows = []
    for pick in shortlist:
        side = str(pick.get("side") or "")
        family = INDEX_FAMILY.get(side)
        grade = grades.get((family, side), NOT_TESTED) if family else NOT_TESTED
        dist = pick.get("distance_pct")
        failing = None
        if grade not in op.RANKED:
            failing = GATE_UNPROVEN.format(grade=grade.lower())
        elif dist is not None and abs(dist) > op.NEAR_PCT:
            failing = GATE_FAR
        row = {"name": pick.get("symbol"), "side": side, "family": family, "grade": grade, "distance_pct": dist,
               "level": pick.get("level"), "level_kind": pick.get("level_kind"), "close": pick.get("close"),
               "failing_gate": failing, "unusual": unusual_bars.words(pick.get("unusual") or [])}
        row["why_not"] = op.why_not(row)
        row["strength"] = strength_words(pick)
        rows.append(row)
    return rows


def build_board(view: dict | None, grades: dict[tuple[str, str], str] | None, grades_error: str | None = None) -> dict:
    """The read's body. ``view``: the scanner's view (None before its first scan); ``grades``: grade_map or None."""
    if view is None:
        return {"state": "NONE", "label": op.LABEL, "scope": SCOPE, "note": NONE_NOTE, "ranked": [], "unproven": [], "near": [],
                "silence": None, "sample": {"scanned": 0, "listed": 0}}
    rows = candidates(view.get("shortlist") or [], grades or {})
    board = op.rank(rows)
    return {"state": "READY", **board, "scope": SCOPE, "at": view.get("at"), "session": view.get("session"),
            "unusual_label": unusual_bars.LABEL,
            "day_shape": [f"{SHAPE_WINDOWS[w]}: {d['words']}" for w, d in (view.get("day_shape") or {}).items() if d and d.get("state") != "not read"],
            "grades_note": grades_error or ("Grades are the Backtest page's evidence grades per rule family; "
                                           "a family with no grade is NOT TESTED."),
            "sample": {"scanned": view.get("scanned"), "universe": view.get("universe"), "listed": len(rows)}}


def build_router(view: Callable[[], dict | None], families: Callable[[], Awaitable[dict | None]],
                 clock: Callable[[], float] = time.monotonic) -> APIRouter:
    """``view``: the scanner's view; ``families``: awaits the Backtest page's Families body (rows with grades)."""
    router = APIRouter()
    kept: dict[str, Any] = {"at": None, "grades": None, "error": None}

    async def grades() -> tuple[dict | None, str | None]:
        now = clock()
        if kept["at"] is not None and now - kept["at"] < GRADE_TTL_S:
            return kept["grades"], kept["error"]
        try:
            kept.update(grades=grade_map(await families()), error=None)
        except Exception as exc:  # noqa: BLE001 - stated on the board; never an empty or invented grade
            log.warning("opportunities_grades_unreadable", exc_info=True)
            kept.update(grades=None, error=f"The evidence grades could not be read ({type(exc).__name__}): every name shows as not tested.")
        kept["at"] = now
        return kept["grades"], kept["error"]

    @router.get("/api/ideas/opportunities")
    async def opportunities_read() -> dict:
        body = view()
        if body is None:
            return build_board(None, None)
        got, error = await grades()
        return build_board(body, got, error)
    return router


async def families_body(prepared) -> dict:
    """The Families rows with their grades, without the register or curves (those parts are not needed to grade)."""
    from ideas import backtest_view_parts as parts
    summary = await prepared.summary()
    research = await asyncio.to_thread(prepared.research)
    return await asyncio.to_thread(parts.families_tab, summary, None, None, None, research)
