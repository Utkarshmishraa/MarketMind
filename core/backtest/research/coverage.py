"""T-3721 step 1: the coverage matrix (market condition x idea kind) from RECORDED sessions and alerts, and which empty or thin
cells can be calibrated now. RESEARCH, read-only, never a gate. Pure: the caller reads the recorded sessions and the live
alerts (a read-only copy of the ideas store) and the history counts; this module only counts and judges.

A cell is the alerts a kind produced under a condition, the sessions with at least one, and the rules (families) behind them.
``GAP`` = no alert although the condition happened, ``THIN`` = alerts on fewer than ``THIN_SESSIONS`` sessions, otherwise
``COVERED``. A condition that never happened in the recorded sessions is ``NOT SEEN`` (its cells are not gaps, they are unknown).

``calibratable`` answers step 2's first question for each GAP / THIN / NOT SEEN cell: can a candidate rule be tested NOW?
Only when the kind has a history to replay (``kind_history``: a text for a kind that has one, MODELLED premiums on the
underlying's bars, and None for a kind that has none, e.g. multi-leg quotes) and the condition has at least
``MIN_HISTORY_SESSIONS`` sessions of history (``history_sessions``; a condition with none, e.g. event days before the
event calendar starts, cannot be). Everything else says why not. The answer is a label for the owner (step 3), never a rule.
"""
from __future__ import annotations

from collections import defaultdict

LABEL = ("RESEARCH / READ-ONLY: counted from recorded live sessions and alerts; a gap is a fact about what alerted, not a "
         "claim that a rule would be right there")
THIN_SESSIONS = 3          # the matrix's own convention: alerts on 1-2 sessions are thin
MIN_HISTORY_SESSIONS = 100  # UNCALIBRATED: fewer history sessions with the condition cannot carry a train / validate / test split
GAP, THIN, COVERED, NOT_SEEN = "GAP", "THIN", "COVERED", "NOT SEEN"


def matrix(sessions: dict[str, set], alerts: list[dict], conditions: list[str], kinds: list[str], top_families: int = 3) -> dict:
    """``sessions``: {ISO session: the conditions that held on it}. ``alerts``: dicts with ``session``, ``kind``, ``family`` and
    ``conditions`` (the conditions that held when it fired: day ones and its own hour ones). -> {"label", "sessions",
    "matrix": {condition: {"sessions": n, kind: {"alerts", "sessions_with_alert", "families", "state"}}}}."""
    out: dict = {}
    for cond in conditions:
        seen = sum(1 for held in sessions.values() if cond in held)
        row: dict = {"sessions": seen}
        for kind in kinds:
            hit = [a for a in alerts if a["kind"] == kind and cond in a["conditions"]]
            fams: dict[str, int] = defaultdict(int)
            for a in hit:
                fams[a.get("family") or "unknown"] += 1
            days = len({a["session"] for a in hit})
            state = NOT_SEEN if not seen else GAP if not hit else THIN if days < THIN_SESSIONS else COVERED
            row[kind] = {"alerts": len(hit), "sessions_with_alert": days, "state": state,
                         "families": dict(sorted(fams.items(), key=lambda kv: (-kv[1], kv[0]))[:top_families])}
        out[cond] = row
    return {"label": LABEL, "sessions": len(sessions), "matrix": out}


def calibratable(mx: dict, history_sessions: dict[str, int], kind_history: dict[str, str | None]) -> dict:
    """For every GAP / THIN / NOT SEEN cell: ``{"now": bool, "why": str}``, plus the list of cells to take to the owner."""
    cells, now = {}, []
    for cond, row in mx["matrix"].items():
        for kind, cell in row.items():
            if kind == "sessions" or cell["state"] == COVERED:
                continue
            have = int(history_sessions.get(cond) or 0)
            basis = kind_history.get(kind)
            if basis is None:
                verdict = {"now": False, "why": f"{kind} has no history to replay"}
            elif have < MIN_HISTORY_SESSIONS:
                verdict = {"now": False, "why": f"only {have} history sessions with {cond} (needs {MIN_HISTORY_SESSIONS})"}
            else:
                verdict = {"now": True, "why": f"{have} history sessions with {cond}; {basis}"}
            cells[f"{cond} | {kind}"] = {"state": cell["state"], **verdict}
            if verdict["now"]:
                now.append(f"{cond} | {kind}")
    return {"label": LABEL, "cells": cells, "calibratable_now": sorted(now),
            "blocked": sorted(k for k, v in cells.items() if not v["now"])}
