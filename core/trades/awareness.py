"""T-3775 slice (roadmap Phase 1, design V-21, trades owns this store): awareness snapshots, the evidence store of what
MarketMind showed the trader at the moments of his own trades, so every awareness feature can later be measured against
what he did. EVIDENCE ONLY: nothing here shows advice, gates, sizes or alerts, and nothing places, modifies or cancels
an order (D-006).

One writer per store (migration 20, ``awareness_snapshots`` in the Tracker's file): the trades service writes it, from
the position record it already holds, in the same transaction as the event that marks the moment:

* ``ENTRY``  the leg's first read (``personal_legs._save_opened``): the position, its price and where it came from;
* ``PLAN``   the first time the plan (stop, targets, invalidation) was on the screen for a leg that has an ENTRY
             snapshot (``PersonalTracker.record_awareness``, each worker pass): the plan he could see right after he
             entered. A leg opened before this store existed has no ENTRY snapshot and is never given a late one;
* ``ADD``    lots added (``_position_added``): the plan and risk in force at that add;
* ``EXIT``   the close (``_close``): the plan in force and the alerts the leg had shown (sounded or folded), and the exit.

Each row is JSON facts with a ``params_hash`` (the code commit and config id of the process, and the method and
version of the levels shown) and is append-only (triggers refuse UPDATE and DELETE), unique per (position, moment,
discriminator) so a restart or a second pass never writes a moment twice. What the IDEAS service showed (the idea card,
the pre-trade check, the market mood) is that service's own store (one writer per store): ``read`` joins it read-only
through the leg's recorded idea match (trades.idea_match), never copies it. No screenshots.

``plan_outcome`` is the one price-only reading of a closed leg against the plan it entered with (R, the stop and the
targets reached, whether it left before or after the plan's own exits); the day review (T-3769) uses it too."""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from hashlib import sha256
from typing import Any

from shared.contracts.kite_session import account_of_key
from shared.contracts.numeric import parse_number
from trades import idea_match, position_state

log = logging.getLogger("trades.personal_trades")   # the tracker's one logger (shared.observability configures it)

TABLE = "awareness_snapshots"
MOMENTS = ("ENTRY", "PLAN", "ADD", "EXIT")
VERSION = 1
LABEL = ("What MarketMind showed at the moment of your trade, as it held it then. Evidence for later review: "
         "advice is never in it and nothing is ordered")
ALERTS_KEPT = 20   # the newest events of the leg listed in an ADD / EXIT snapshot (EVENTS_KEPT of the trade file)
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS awareness_snapshots (seq INTEGER PRIMARY KEY AUTOINCREMENT, position_id TEXT NOT NULL, "
    "account_id TEXT NOT NULL DEFAULT 'primary', "
    "moment TEXT NOT NULL CHECK (moment IN ('ENTRY','PLAN','ADD','EXIT')), discriminator TEXT NOT NULL DEFAULT '', "
    "at TEXT NOT NULL, params_hash TEXT NOT NULL, facts_json TEXT NOT NULL)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_awareness_once ON awareness_snapshots(position_id, moment, discriminator)",
    "CREATE INDEX IF NOT EXISTS idx_awareness_at ON awareness_snapshots(at)",
    "CREATE TRIGGER IF NOT EXISTS awareness_snapshots_no_update BEFORE UPDATE ON awareness_snapshots "
    "BEGIN SELECT RAISE(ABORT, 'awareness_snapshots is append-only (T-3775)'); END",
    "CREATE TRIGGER IF NOT EXISTS awareness_snapshots_no_delete BEFORE DELETE ON awareness_snapshots "
    "BEGIN SELECT RAISE(ABORT, 'awareness_snapshots is append-only (T-3775)'); END",
)
LEVEL_KEYS = ("stop", "targets", "underlying_invalidation", "method", "label", "config_version", "status")


def _levels(levels: Any) -> dict | None:
    return {k: levels.get(k) for k in LEVEL_KEYS} if isinstance(levels, dict) else None


def _iso(at: datetime) -> str:
    return at.isoformat()


def params_hash(pos: dict, provenance: dict | None) -> str:
    """The settings the facts were made under: this process's code commit and config id, and the method and version of
    the levels on show. Equal hashes = the same rules showed the same plan."""
    levels = pos.get("levels") if isinstance(pos.get("levels"), dict) else {}
    params = {"provenance": provenance or {}, "levels_method": levels.get("method"),
              "levels_config_version": levels.get("config_version")}
    return sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _alert(event: dict) -> dict:
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else event
    alert = payload.get("alert") if isinstance(payload.get("alert"), dict) else {}
    return {"type": event.get("type") or payload.get("event_type"), "at": event.get("at") or payload.get("emitted_at"),
            "sounded": alert.get("sounds"), "why": alert.get("why"), "message": payload.get("message")}


def facts_of(pos: dict, moment: str, events: list[dict] | None = None) -> dict[str, Any]:
    """The facts of one moment, from the position record as the tracker holds it (pure: nothing read, no clock)."""
    if moment not in MOMENTS:
        raise ValueError(f"moment {moment!r} is not one of {MOMENTS}")
    out: dict[str, Any] = {
        "version": VERSION, "moment": moment,
        "position": {"name": pos.get("display_name") or pos.get("tradingsymbol"), "tradingsymbol": pos.get("tradingsymbol"),
                     "kind": pos.get("kind"), "side": pos.get("side"), "quantity": parse_number(pos.get("quantity")),
                     "lot_size": parse_number(pos.get("lot_size")), "avg_price": parse_number(pos.get("avg_price")),
                     "avg_basis": pos.get("avg_basis"), "anchor_entry": parse_number(pos.get("anchor_entry")),
                     "expiry": pos.get("expiry"), "strike": pos.get("strike"),
                     "option_type": pos.get("option_type"), "product": pos.get("product"),
                     "carried": bool(pos.get("carried")), "opened_at": pos.get("opened_at"),
                     "opened_at_basis": pos.get("opened_at_basis")},
        "price": {"ltp": parse_number(pos.get("ltp")), "source": pos.get("price_source"), "at": pos.get("price_at")},
        "plan": {"levels": _levels(pos.get("levels")), "levels_at_entry": _levels(pos.get("levels_at_entry")),
                 "current_stop": parse_number(pos.get("current_stop")), "trail_state": pos.get("trail_state"),
                 "user_plan": pos.get("user_plan"), "targets_hit": pos.get("targets_hit")},
        "state_line": position_state.state_line(pos),
    }
    if moment in ("ADD", "EXIT"):
        out["alerts"] = [_alert(e) for e in (events or [])[-ALERTS_KEPT:]]
    if moment == "EXIT":
        out["exit"] = {"price": parse_number(pos.get("exit_price")), "basis": pos.get("exit_price_basis"),
                       "close_kind": pos.get("close_kind"), "closed_at": pos.get("closed_at"),
                       "realised": parse_number(pos.get("realised"))}
    return out


def record(conn: sqlite3.Connection, pos: dict, moment: str, at: datetime, *, discriminator: str = "",
           events: list[dict] | None = None, provenance: dict | None = None) -> bool:
    """Append one snapshot; False when this (position, moment, discriminator) is already stored. Never updates."""
    facts = facts_of(pos, moment, events)
    return conn.execute(
        "INSERT OR IGNORE INTO awareness_snapshots (position_id, account_id, moment, discriminator, at, params_hash, "
        "facts_json) VALUES (?,?,?,?,?,?,?)",
        (pos["id"], account_of_key(pos.get("position_key") or ""), moment, discriminator, _iso(at), params_hash(pos, provenance),
         json.dumps(facts, sort_keys=True, default=str))).rowcount == 1


def record_safely(conn: sqlite3.Connection, pos: dict, moment: str, at: datetime, **kw: Any) -> bool:
    """``record`` for the tracker's own paths: the evidence store must never stop the tracking of a live trade, so a
    failed write is a warning in the log (moment and error class, never the facts) and the trade goes on."""
    try:
        return record(conn, pos, moment, at, **kw)
    except (sqlite3.Error, ValueError, TypeError) as exc:
        log.warning("awareness_snapshot_failed moment=%s error=%s", moment, type(exc).__name__,
                    extra={"error_class": type(exc).__name__})
        return False


def events_of(conn: sqlite3.Connection, position_id: str) -> list[dict]:
    """The leg's stored events, oldest first (type, time, payload)."""
    rows = conn.execute("SELECT type, at, payload FROM personal_events WHERE position_id=? ORDER BY at, rowid",
                        (position_id,)).fetchall()
    return [{"type": r[0], "at": r[1], "payload": json.loads(r[2])} for r in rows]


def plan_pending(conn: sqlite3.Connection, open_positions: list[dict]) -> list[dict]:
    """The open legs that have an ENTRY snapshot, no PLAN snapshot yet, and a plan on screen now."""
    ids = [p["id"] for p in open_positions if p.get("levels")]
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    entered = {r[0] for r in conn.execute(
        f"SELECT position_id FROM awareness_snapshots WHERE moment='ENTRY' AND position_id IN ({marks})", ids)}
    planned = {r[0] for r in conn.execute(
        f"SELECT position_id FROM awareness_snapshots WHERE moment='PLAN' AND position_id IN ({marks})", ids)}
    return [p for p in open_positions if p["id"] in entered and p["id"] not in planned and p.get("levels")]


def plan_outcome(*, side: str | None, entry: float | None, exit_price: float | None, stop: float | None,
                 targets: list | None) -> dict[str, Any]:
    """A closed leg against the plan it entered with, from prices alone (no tolerance, no judgement of the trader):
    R (the move from the entry in units of the planned risk), the stop and targets the exit reached, and ``left``:
    ``past_stop`` (the exit was worse than the plan's stop), ``at_target`` (at least the first target was reached),
    ``between`` (the exit stood between the stop and the first target, so it left before the plan's own exits) or
    ``unknown`` (a price of the plan is missing: never guessed)."""
    sign = -1.0 if str(side or "").upper() == "SELL" else 1.0
    ends = [parse_number(t) for t in (targets or [])]
    ends = [t for t in ends if t is not None]
    out: dict[str, Any] = {"basis": "prices only: the plan's stop and targets against the entry and the exit",
                           "r_multiple": None, "stop_reached": None, "targets_reached": None, "left": "unknown"}
    entry, exit_price, stop = parse_number(entry), parse_number(exit_price), parse_number(stop)
    if entry is None or exit_price is None or stop is None:
        return out
    per_unit = abs(entry - stop)
    if per_unit:
        out["r_multiple"] = round(sign * (exit_price - entry) / per_unit, 2)
    out["stop_reached"] = sign * (exit_price - stop) <= 0
    out["targets_reached"] = sum(1 for t in ends if sign * (exit_price - t) >= 0)
    if sign * (exit_price - stop) < 0:
        out["left"] = "past_stop"
    elif out["targets_reached"]:
        out["left"] = "at_target"
    elif ends:
        out["left"] = "between"
    return out


def read(conn: sqlite3.Connection, position_id: str) -> dict[str, Any]:
    """The evidence of one leg: its snapshots in order, the idea it came from (the recorded match, joined read-only; the
    idea's own card is the ideas service's store) and the closed leg against its plan. Read only."""
    rows = conn.execute("SELECT seq, moment, discriminator, at, params_hash, facts_json FROM awareness_snapshots "
                        "WHERE position_id=? ORDER BY seq", (position_id,)).fetchall()
    snapshots = [{"seq": r[0], "moment": r[1], "discriminator": r[2], "at": r[3], "params_hash": r[4],
                  "facts": json.loads(r[5])} for r in rows]
    out: dict[str, Any] = {"label": LABEL, "position_id": position_id, "snapshots": snapshots,
                           "idea": idea_match.matches_for(conn, [position_id]).get(position_id), "outcome": None}
    exit_snap = next((s for s in snapshots if s["moment"] == "EXIT"), None)
    if exit_snap is None:
        return out
    facts = exit_snap["facts"]
    plan = facts["plan"]
    entered = plan.get("levels_at_entry") or next((s["facts"]["plan"].get("levels") for s in snapshots
                                                   if s["moment"] == "PLAN"), None) or plan.get("levels") or {}
    out["outcome"] = plan_outcome(side=facts["position"].get("side"), entry=facts["position"].get("anchor_entry") or facts["position"].get("avg_price"),
                                  exit_price=(facts.get("exit") or {}).get("price"), stop=entered.get("stop"),
                                  targets=entered.get("targets"))
    out["outcome"]["alerts_shown"] = len(facts.get("alerts") or [])
    out["outcome"]["alerts_sounded"] = sum(1 for a in facts.get("alerts") or [] if a.get("sounded"))
    return out
