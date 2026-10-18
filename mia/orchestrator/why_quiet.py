"""T-1060 (owner 19 Oct, from the friend's decision matrix: per index each gate's value and the decision): why no alert
right now, per idea family, for one IST session.

For each family: the ideas the engine produced, how many reached you as alerts, how many were held back and by which rule
(``idea_notify_log``, the same record GET /monitor ``silenced`` reads), the latest backtest-gate verdict recorded on that
family's ideas, and a plain one-line verdict. Read-only; it never changes a gate, approves, alerts or orders anything,
and an unreadable store is stated, never shown as zero.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from orchestrator.ideas.series import IST

log = logging.getLogger(__name__)   # routed through market_observability by the service setup

GATE_WORDS = {   # the backtest gate's codes in plain words (owner 19 Oct: sensible at a glance)
    "UNPROVEN_FAMILY": "family not proven yet", "REGIME_INELIGIBLE": "not proven in today's market type",
    "DIRECTION_FILTER_UNAVAILABLE": "direction check unavailable", "NO_CACHE": "no backtest results yet",
    "INSUFFICIENT_SAMPLE": "too few past trades to judge",
}
REASON_WORDS = {
    "min_score": "score below the minimum", "session_budget": "the day's alert budget was full",
    "follows_silenced_idea": "follows a held-back idea", "levels_invalid": "levels did not check out",
    "duplicate": "repeat of an alert already shown", "cap": "your daily alert cap was reached",
}


def _gate(detail_json: str | None) -> dict | None:
    try:
        detail = json.loads(detail_json) if detail_json else {}
    except (TypeError, ValueError):
        return None
    gate = detail.get("backtest_gate") if isinstance(detail, dict) else None
    if not isinstance(gate, dict):
        return None
    return {k: gate.get(k) for k in ("verdict", "code", "mode", "reason")}


def summarize(ideas: list[dict], notify: list[dict], gates: dict[str, dict]) -> list[dict]:
    """Pure: one row per family from the session's ideas, notify-log rows and latest gate per family (tested)."""
    fams: dict[str, dict] = {}
    for idea in ideas:
        f = fams.setdefault(idea["family"] or "UNKNOWN", {"family": idea["family"] or "UNKNOWN", "ideas": 0, "alerted": 0,
                                                        "held": 0, "held_by": {}, "last_idea_at": None})
        f["ideas"] += 1
        at = idea.get("entry_at")
        if at and (f["last_idea_at"] is None or at > f["last_idea_at"]):
            f["last_idea_at"] = at
    # live check 19 Oct: one idea can log several entry events (found, then triggered), so counts are per IDEA: alerted
    # when any of its entry events reached you, else held back by the rule of its latest held event
    per_idea: dict[tuple, dict] = {}
    for n, row in enumerate(notify):
        key = (row["family"] or "UNKNOWN", row.get("idea_id") or f"row{n}")
        cur = per_idea.setdefault(key, {"shown": False, "reason": None})
        if row["shown"]:
            cur["shown"] = True
        else:
            cur["reason"] = row["reason"] or "unknown"
    for (family, _), state in per_idea.items():
        f = fams.setdefault(family, {"family": family, "ideas": 0, "alerted": 0, "held": 0, "held_by": {}, "last_idea_at": None})
        if state["shown"]:
            f["alerted"] += 1
        else:
            f["held"] += 1
            f["held_by"][state["reason"]] = f["held_by"].get(state["reason"], 0) + 1
    rows = []
    for name, f in sorted(fams.items()):
        gate = gates.get(name)
        held = ", ".join(f"{n} {REASON_WORDS.get(r, r.replace('_', ' '))}" for r, n in
                         sorted(f["held_by"].items(), key=lambda kv: -kv[1]))
        if not f["ideas"] and not f["alerted"] and not f["held"]:
            verdict = "No setup found yet"
        elif f["alerted"]:
            verdict = f"{f['alerted']} alerted" + (f"; {f['held']} held back ({held})" if f["held"] else "")
        elif f["held"]:
            verdict = f"Nothing alerted: {f['held']} held back ({held})"
        else:
            verdict = "Ideas found, none at an entry yet"
        gate_text = None
        if gate:
            what = "passes" if gate.get("verdict") == "PASS" else GATE_WORDS.get(gate.get("code"), str(gate.get("code") or "not recorded").replace("_", " ").lower())
            gate_text = what + (" · shown only, not blocking" if gate.get("mode") == "shadow" and gate.get("verdict") != "PASS" else "")
        rows.append({**f, "gate": gate, "gate_text": gate_text, "verdict": verdict})
    return rows


def build(store, session: date) -> dict:
    day = session.isoformat()
    try:
        with store.connect() as conn:
            ideas = [dict(r) for r in conn.execute(
                "SELECT idea_id, family, entry_at FROM ideas WHERE mode=? AND opened_session=?", (store.mode, day))]
            notify = [dict(r) for r in conn.execute(
                "SELECT idea_id, family, shown, reason FROM idea_notify_log WHERE mode=? AND session=?", (store.mode, day))]
            gates: dict[str, dict] = {}
            for r in conn.execute(
                    "SELECT i.family AS family, e.detail_json AS detail_json FROM idea_events e JOIN ideas i ON i.idea_id = e.idea_id"
                    " WHERE i.mode=? AND i.opened_session=? AND e.detail_json LIKE '%backtest_gate%' ORDER BY e.at", (store.mode, day)):
                g = _gate(r["detail_json"])
                if g:
                    gates[r["family"] or "UNKNOWN"] = g   # the latest verdict per family wins
    except Exception as exc:  # noqa: BLE001 - stated, never zero
        log.warning("why_quiet_unreadable error=%s", type(exc).__name__)
        return {"session": day, "state": "UNAVAILABLE", "reason": f"idea store unreadable ({type(exc).__name__})", "families": []}
    rows = summarize(ideas, notify, gates)
    return {"session": day, "state": "OK" if rows else "EMPTY", "families": rows,
            "as_of": datetime.now(IST).isoformat(),
            "basis": "Ideas the engine produced on this session, the alerts that reached you and the rules that held the rest "
                     "back (idea_notify_log), with the latest backtest-gate verdict per family. Read-only."}


def build_router(store) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/ideas/why-quiet")
    def why_quiet(session: date | None = Query(default=None)) -> Any:   # sync def: threadpool (SQLite reads)
        try:
            return build(store, session or datetime.now(IST).date())
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(503, "Why-no-alert summary unavailable; check Operations.") from exc

    return router
