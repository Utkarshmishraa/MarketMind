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

from ideas.ideas.series import IST

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

GATE_WORDS = {   # the backtest gate's codes in plain words (owner 19 Oct: sensible at a glance)
    "UNPROVEN_FAMILY": "family not proven yet", "REGIME_INELIGIBLE": "not proven in today's market type",
    "DIRECTION_FILTER_UNAVAILABLE": "direction check unavailable", "NO_CACHE": "no backtest results yet",
    "INSUFFICIENT_SAMPLE": "too few past trades to judge",
}
REASON_WORDS = {
    # T-3200: the alert filter's reasons come from its own table (reason_text below)
    "min_score": "score below the minimum", "session_budget": "the day's alert budget was full",
    "follows_silenced_idea": "follows a held-back idea", "levels_invalid": "levels did not check out",
    "duplicate": "repeat of an alert already shown", "cap": "your daily alert cap was reached",
    # T-2401: holds recorded on the idea's own entry card (idea store), not in idea_notify_log
    "regime_against": "against the market trend",
    "backtest_hold": "held by the backtest", "direction_conflict": "an opposite idea on the same stock is live",
    "liquidity": "quote too thin to trade", "quote_pending": "no live quote yet",
    "information_only": "shown as information only",
}


def reason_text(reason: str) -> str:
    """One held-back reason in plain words, a filter reason from the filter's own table; never a code on screen."""
    from ideas.alerts import alert_filter
    return alert_filter.reason_words(reason) or REASON_WORDS.get(reason, reason.replace("_", " "))


def filter_line(cfg: dict | None) -> dict | None:
    """T-3200: what the Desk says about the alert filter while it is on (None when off, or when the file is invalid and every idea sounds): the level's own line from alerts.yaml."""
    if not cfg:
        return None
    from ideas.alerts import alert_filter
    level = str(cfg.get("rung") or "the chosen level")
    return {"level": level, "text": f"The alert filter is on at level {level}. {cfg.get('line') or ''} {alert_filter.bar_words(cfg.get('rising_bar'))} What it keeps quiet stays recorded here, with its reason.".replace("  ", " ")}


# T-2401: the holds a routed entry card can carry, in the order the idea store applies them (IdeaStore.save_ideas: the
# backtest hold first, then the direction arbiter, the regime rule)
CARD_HOLDS = ("backtest_hold", "direction_conflict", "regime_against")
OPEN_CARD = ("PENDING_APPROVAL", "APPROVED", "REJECTED", "LAPSED")   # the card reached the trader as approvable


def card_holds(cards: list[dict], quotes: dict[str, str | None]) -> dict[str, str]:
    """Pure (tested): {idea_id: why its entry did not reach the trader as a takeable card}. ``cards``: the session's
    entry cards {idea_id, status, regime_held, conflict_held, backtest_held}, oldest first; ``quotes``:
    {idea_id: the quote verdict when its card was first shown}. An idea with a card that reached the trader as
    approvable is held only by its quote (THIN -> liquidity, NO_QUOTE -> quote_pending); otherwise its latest card
    names the rule that kept it information only."""
    by_idea: dict[str, list[dict]] = {}
    for card in cards:
        by_idea.setdefault(card["idea_id"], []).append(card)
    out: dict[str, str] = {}
    for idea_id, rows in by_idea.items():
        if any(r["status"] in OPEN_CARD for r in rows):
            verdict = quotes.get(idea_id)
            if verdict == "THIN":
                out[idea_id] = "liquidity"
            elif verdict == "NO_QUOTE":
                out[idea_id] = "quote_pending"
            continue
        last = rows[-1]
        if last["status"] == "HELD_BACKTEST" or last.get("backtest_held"):
            out[idea_id] = "backtest_hold"
        elif last.get("conflict_held"):
            out[idea_id] = "direction_conflict"
        elif last.get("regime_held"):
            out[idea_id] = "regime_against"
        else:
            out[idea_id] = "information_only"
    return out


def _gate(detail_json: str | None) -> dict | None:
    try:
        detail = json.loads(detail_json) if detail_json else {}
    except (TypeError, ValueError):
        return None
    gate = detail.get("backtest_gate") if isinstance(detail, dict) else None
    if not isinstance(gate, dict):
        return None
    return {k: gate.get(k) for k in ("verdict", "code", "mode", "reason")}


def summarize(ideas: list[dict], notify: list[dict], gates: dict[str, dict],
              holds: dict[str, str] | None = None) -> list[dict]:
    """Pure: one row per family from the session's ideas, notify-log rows and latest gate per family (tested).
    T-2401: ``holds`` ({idea_id: reason}, ``card_holds``): an idea routed to the inbox whose card was held
    (regime, backtest, liquidity, quote) counts as held back by that reason, not as alerted.
    T-2913 (owner 5 Nov 12:40: INTRADAY_BREAKOUT 37 ideas vs 63 held back): 'ideas' counts the STORED ideas, but a
    candidate held back before it was stored (a duplicate option, attached to a live idea) is only in the notify log, so
    the row did not add up. ``setups`` = every candidate seen (stored ideas and notify-log ids, once each) and
    ``waiting`` = the stored ideas with no entry event yet, so every row reconciles: setups = alerted + held + waiting,
    and the held_by reasons sum to held. 'ideas' keeps its meaning (served shape: fields added, none renamed)."""
    holds = holds or {}
    fams: dict[str, dict] = {}
    seen: dict[str, set] = {}   # T-2913: every candidate id of a family (stored ideas and notify-log ids)

    def family_row(name: str) -> dict:
        return fams.setdefault(name, {"family": name, "ideas": 0, "alerted": 0, "held": 0, "held_by": {},
                                      "last_idea_at": None})
    for n, idea in enumerate(ideas):
        f = family_row(idea["family"] or "UNKNOWN")
        seen.setdefault(f["family"], set()).add(idea.get("idea_id") or f"idea{n}")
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
    for (family, idea_id), state in per_idea.items():
        if state["shown"] and idea_id in holds:   # T-2401: routed, but its card was held
            state.update(shown=False, reason=holds[idea_id])
        f = family_row(family)
        seen.setdefault(family, set()).add(idea_id)
        if state["shown"]:
            f["alerted"] += 1
        else:
            f["held"] += 1
            f["held_by"][state["reason"]] = f["held_by"].get(state["reason"], 0) + 1
    rows = []
    for name, f in sorted(fams.items()):
        f["setups"] = len(seen.get(name, ()))
        f["waiting"] = f["setups"] - f["alerted"] - f["held"]   # stored, no entry event yet (not at an entry)
        gate = gates.get(name)
        held = ", ".join(f"{n} {reason_text(r)}" for r, n in sorted(f["held_by"].items(), key=lambda kv: -kv[1]))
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
            gate_text = what + (" · shown only, not blocking" if gate.get("mode") == "advisory" and gate.get("verdict") != "PASS" else "")
        rows.append({**f, "gate": gate, "gate_text": gate_text, "verdict": verdict})
    return rows


def idea_lane(kind: str | None, symbol: str | None) -> str:
    """T-2951: an idea's asset lane from its stored kind and symbol (the Desk rows' desk_action.asset_lane words)."""
    from ideas.ideas import desk_action
    return desk_action.asset_lane({"payload": {"kind": kind or "", "symbol": symbol or ""}})


def by_lane(ideas: list[dict], notify: list[dict], gates: dict[str, dict], holds: dict[str, str]) -> dict:
    """Pure (tested): T-2951 (5 Nov: 19 index option ideas among 824 stock-option ideas): the same per-family summary
    for each asset lane on its own (index options first), so the index ideas' counts are never buried. A notify-log row
    takes its idea's lane; one whose idea is not stored takes its segment's (STOCK, else OTHER)."""
    from ideas.ideas import desk_action
    lane_of = {i.get("idea_id"): idea_lane(i.get("kind"), i.get("symbol")) for i in ideas}
    out = {}
    for lane in desk_action.ASSET_LANES:
        mine = [i for i in ideas if lane_of.get(i.get("idea_id")) == lane]
        logs = [r for r in notify if lane_of.get(r.get("idea_id"),
                                                 "STOCK" if str(r.get("segment") or "").upper() == "STOCK" else "OTHER") == lane]
        if mine or logs:
            rows = summarize(mine, logs, gates, holds)
            out[lane] = {"label": desk_action.ASSET_LANE_WORDS[lane], "families": rows,
                         **{k: sum(r[k] for r in rows) for k in ("setups", "alerted", "held", "waiting")}}
    return out


def build(store, session: date) -> dict:
    day = session.isoformat()
    try:
        with store.connect() as conn:
            ideas = [dict(r) for r in conn.execute(
                "SELECT idea_id, family, entry_at, kind, symbol FROM ideas WHERE mode=? AND opened_session=?",
                (store.mode, day))]
            notify = [dict(r) for r in conn.execute(
                "SELECT idea_id, family, shown, reason, segment FROM idea_notify_log WHERE mode=? AND session=?",
                (store.mode, day))]
            gates: dict[str, dict] = {}
            for r in conn.execute(
                    "SELECT i.family AS family, e.detail_json AS detail_json FROM idea_events e JOIN ideas i ON i.idea_id = e.idea_id"
                    " WHERE i.mode=? AND i.opened_session=? AND e.detail_json LIKE '%backtest_gate%' ORDER BY e.at", (store.mode, day)):
                g = _gate(r["detail_json"])
                if g:
                    gates[r["family"] or "UNKNOWN"] = g   # the latest verdict per family wins
            cards, quotes = _cards(conn, store.mode, day)
    except Exception as exc:  # noqa: BLE001 - stated, never zero
        log.warning("why_quiet_unreadable error=%s", type(exc).__name__)
        return {"session": day, "state": "UNAVAILABLE", "reason": f"idea store unreadable ({type(exc).__name__})", "families": []}
    holds = card_holds(cards, quotes)
    rows = summarize(ideas, notify, gates, holds)
    return {"session": day, "state": "OK" if rows else "EMPTY", "families": rows,
            "by_lane": by_lane(ideas, notify, gates, holds),   # T-2951
            "as_of": datetime.now(IST).isoformat(), "alert_filter": _filter_now(),
            "basis": "Ideas the engine produced on this session, the alerts that reached you and the rules that held the rest "
                     "back (idea_notify_log, and each idea's entry card: market trend, backtest, quote), "
                     "with the latest backtest-gate verdict per family. Read-only."}


def _filter_now() -> dict | None:
    from ideas.alerts import service as alert_service
    return filter_line((alert_service.inbox_tiers() or {}).get("alert_filter"))


def _cards(conn, mode: str, day: str) -> tuple[list[dict], dict[str, str | None]]:
    """T-2401: the session's entry cards with the holds they carry, and each idea's first-shown quote verdict."""
    from ideas.ideas.level_check import ENTRY_TYPES
    from ideas.inbox import IDEA_ID_EXPR
    marks = ",".join("?" * len(ENTRY_TYPES))
    cards = [dict(r) for r in conn.execute(
        f"SELECT {IDEA_ID_EXPR} AS idea_id, status,"
        " json_extract(payload_json, '$.intraday_regime.held') AS regime_held,"
        " json_extract(payload_json, '$.direction_conflict.holds_newer') AS conflict_held,"
        " json_extract(payload_json, '$.backtest_hold') IS NOT NULL AS backtest_held"
        f" FROM notification_inbox WHERE {IDEA_ID_EXPR} IN (SELECT idea_id FROM ideas WHERE mode=? AND opened_session=?)"
        f" AND json_extract(payload_json, '$.event_type') IN ({marks})"
        " ORDER BY COALESCE(event_at, received_at), rowid", (mode, day, *ENTRY_TYPES))]
    quotes: dict[str, str | None] = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_alert_snapshots'").fetchone():
        for r in conn.execute("SELECT idea_id, quote_verdict FROM idea_alert_snapshots WHERE mode=? AND session=?"
                              " ORDER BY first_shown_at", (mode, day)):
            quotes[r["idea_id"]] = r["quote_verdict"]   # the latest card shown wins
    return cards, quotes


def build_router(store) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/list/why-quiet")
    def why_quiet(session: date | None = Query(default=None)) -> Any:   # sync def: threadpool (SQLite reads)
        try:
            return build(store, session or datetime.now(IST).date())
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(503, "Why-no-alert summary unavailable; check Operations.") from exc

    @router.get("/api/ideas/list/why-quiet/day")
    def day(session: date | None = Query(default=None)) -> Any:   # T-3111: the end-of-day read; sync def: threadpool
        from ideas.ideas import quiet_log
        from ideas.paper_ledger import PaperLedger, ledger_path
        try:
            ledger = PaperLedger(ledger_path(store.database_path))
            return quiet_log.day_story(store, ledger, session or datetime.now(IST).date())
        except Exception as exc:  # noqa: BLE001
            log.warning("day_story_unreadable error=%s", type(exc).__name__)
            raise HTTPException(503, "The day's alert story is unavailable; check Operations.") from exc

    return router
