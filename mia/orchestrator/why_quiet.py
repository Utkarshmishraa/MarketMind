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
    for row in notify:
        f = fams.setdefault(row["family"] or "UNKNOWN", {"family": row["family"] or "UNKNOWN", "ideas": 0, "alerted": 0,
                                                       "held": 0, "held_by": {}, "last_idea_at": None})
        if row["shown"]:
            f["alerted"] += 1
        else:
            reason = row["reason"] or "unknown"
            f["held"] += 1
            f["held_by"][reason] = f["held_by"].get(reason, 0) + 1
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
        if gate and gate.get("code") and gate.get("verdict") not in (None, "PASS"):
            verdict += f" · backtest gate {gate.get('code')}" + (" (shadow: not blocking)" if gate.get("mode") == "shadow" else "")
        rows.append({**f, "gate": gate, "verdict": verdict})
    return rows


def build(store, session: date) -> dict:
    day = session.isoformat()
    try:
        with store.connect() as conn:
            ideas = [dict(r) for r in conn.execute(
                "SELECT idea_id, family, entry_at FROM ideas WHERE mode=? AND opened_session=?", (store.mode, day))]
            notify = [dict(r) for r in conn.execute(
                "SELECT family, shown, reason FROM idea_notify_log WHERE mode=? AND session=?", (store.mode, day))]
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
