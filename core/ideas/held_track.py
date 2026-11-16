"""T-1588: the held-idea paper track. Every idea the backtest gate held (inbox status HELD_BACKTEST) is scored on paper
exactly like an entered idea, as its own HELD track per family and market type. PAPER / SIMULATED, decision support
only: nothing here approves, releases, sizes or executes anything, no gate imports it, and no order is ever placed,
modified or cancelled.

Which ideas: a LIVE paper-ledger row (ideas/paper_ledger.py: the idea entered) whose entry inbox rows (IDEA /
NEW_IDEA / ACTIVATED of OPTION_IDEA or STOCK_IDEA) were all HELD_BACKTEST, i.e. it never reached the approval queue.

Fills (labelled per row; the quant review 24 Oct: a counterfactual on a thin contract must use the recorded bid at the
exit, never the candle price, or thin contracts look better than they can be traded):
* entry: the recorded ask of the contract on the quote tape within paper_ledger.TAPE_WINDOW_S of the trigger (TAPE),
  else the ask recorded when the card was first shown (ALERT_QUOTE), else the card's entry with the cost model's
  fallback slippage (FALLBACK);
* exit (target, stop or time exit, the idea's own exit event): the recorded bid within the same window (TAPE), else the
  exit event's candle price with fallback slippage (CANDLE).
Costs: config/costs.yaml through option_charges.costs_for (one lot; long premium only, else NOT_MODELLED). A quoted
side already paid the spread, so only the per-unit floor is added there (paper_ledger.paper_row's rule). Stressed net:
the same trade with the slippage multiplied by backtest.yaml gate_cache.cost_stress_multiplier (the gate's own stress).

Market type: the paper ledger's regime_label, the canonical regime stored on the entry event (known at entry; never a
close-based label, which would leak the day's outcome).

Promotion stays MANUAL (owner decision, quant review 24 Oct, config/alert_review.yaml held_track.promotion). A held family
of one market type is put to the owner only when ALL hold: at least ``min_regime_sessions`` forward sessions of that
market type in this track; session-clustered t >= ``min_session_t`` on the pre-registered test (mean net R per lot > 0,
one observation per session); positive expectancy under the stressed (doubled) slippage; and the sign agrees with the
10-year modelled cell of the same regime (the gate's own MODELLED figure stored on the held inbox row). The track only
reports the checks; it never changes a verdict, and one strong day can never pass the session minimum.

Storage: tables paper_held_track / paper_held_track_runs in the paper-ledger side file; written by the paper_ledger
batch run for the same sessions (idempotent per session). CLI (report / backfill on a copy of the data):
    python -m ideas.held_track --session YYYY-MM-DD --db <trading db> [--ledger ...] [--tapes ...] [--json out]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import date
from pathlib import Path
from statistics import mean, stdev

from ideas.inbox import IDEA_ID_EXPR
from quote_tape import first_side_quote
from ideas.paper_ledger import (TAPE_WINDOW_S, LABEL, LIVE, PaperLedger, basis_label, cost_base, ledger_path, floored_at_trigger, load_costs_config, option_costs)
from ideas.clock import parse_aware
from shared.contracts.numeric import to_float

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SCHEMA_VERSION = "held_track/1"
TRACK = "HELD"
HELD_STATUS = "HELD_BACKTEST"
ENTRY_EVENTS = ("IDEA", "NEW_IDEA", "ACTIVATED")
IDEA_CATEGORIES = ("OPTION_IDEA", "STOCK_IDEA")
NOTE = ("HELD (counterfactual) / PAPER / SIMULATED: what 1 lot of an idea the backtest gate held would have made, "
        "bought at the recorded ask at its trigger and sold at the recorded bid at its target, stop or time exit, after "
        "costs. The owner never saw these as approvable; they measure the gate. Promotion is manual only. No order was "
        "or will be placed, modified or cancelled.")
RULE_FILE = Path(__file__).resolve().parents[1] / "config" / "alert_review.yaml"
BACKTEST_FILE = Path(__file__).resolve().parents[1] / "config" / "backtest.yaml"

TABLE = """
CREATE TABLE IF NOT EXISTS paper_held_track (
  idea_id TEXT PRIMARY KEY, session TEXT NOT NULL, track TEXT NOT NULL CHECK (track = 'HELD'),
  family TEXT, regime_label TEXT, kind TEXT, side TEXT, symbol TEXT, tradingsymbol TEXT, lot_size REAL,
  hold_event_id TEXT, hold_code TEXT, entry_at TEXT, card_entry REAL, stop REAL, target_1 REAL, risk_points REAL,
  outcome TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN','CLOSED')), exit_type TEXT, exit_at TEXT,
  entry_fill REAL, entry_fill_basis TEXT, exit_fill REAL, exit_fill_basis TEXT,
  gross_rupees_1_lot REAL, costs_rupees_1_lot REAL, net_rupees_1_lot REAL, net_r REAL,
  stressed_net_rupees_1_lot REAL, cost_basis TEXT,
  modelled_expectancy REAL, modelled_stressed_expectancy REAL, modelled_regime_key TEXT, modelled_n INTEGER,
  modelled_source TEXT);
CREATE INDEX IF NOT EXISTS paper_held_track_cell ON paper_held_track(family, regime_label);
CREATE TABLE IF NOT EXISTS paper_held_track_runs (
  session TEXT PRIMARY KEY, built_at TEXT NOT NULL, rows INTEGER NOT NULL, closed INTEGER NOT NULL,
  fingerprint TEXT NOT NULL, tape_status TEXT);
"""
COLUMNS = ("idea_id", "session", "track", "family", "regime_label", "kind", "side", "symbol", "tradingsymbol",
           "lot_size", "hold_event_id", "hold_code", "entry_at", "card_entry", "stop", "target_1", "risk_points",
           "outcome", "status", "exit_type", "exit_at", "entry_fill", "entry_fill_basis", "exit_fill",
           "exit_fill_basis", "gross_rupees_1_lot", "costs_rupees_1_lot", "net_rupees_1_lot", "net_r",
           "stressed_net_rupees_1_lot", "cost_basis", "modelled_expectancy", "modelled_stressed_expectancy",
           "modelled_regime_key", "modelled_n", "modelled_source")


# -- configuration ---------------------------------------------------------------------------------------------------
def promotion_rule(path: Path = RULE_FILE) -> dict:
    from config_cache import load_yaml   # parsed once per file content (T-1515); an edit applies on the next read
    data = load_yaml(path) or {}
    return dict(data["held_track"]["promotion"])


def stress_multiplier(path: Path = BACKTEST_FILE) -> float:
    from config_cache import load_yaml   # the Desk reads this per card refresh (T-1586): parsed once per content
    data = load_yaml(path) or {}
    return float(data["gate_cache"]["cost_stress_multiplier"])


# -- which ideas were held (read only) -------------------------------------------------------------------------------
def modelled_cell(gate: dict | None) -> dict:
    """The MODELLED figure the gate decided on, as stored on the held inbox row: the cell it used (own, else peer), else
    the older-version figure the 22 Oct night release kept (``older_version``). Empty when none is stored."""
    gate = gate if isinstance(gate, dict) else {}
    cell = gate.get("cell") if isinstance(gate.get("cell"), dict) else {}
    for name in ("own", "peer"):
        found = cell.get(name)
        if isinstance(found, dict) and to_float(found.get("expectancy")) is not None:
            return {"expectancy": to_float(found.get("expectancy")),
                    "stressed_expectancy": to_float(found.get("stressed_expectancy")),
                    "regime_key": found.get("regime_key"), "n": found.get("n"), "source": name.upper()}
    older = gate.get("older_version")
    if isinstance(older, dict) and to_float(older.get("expectancy")) is not None:
        return {"expectancy": to_float(older.get("expectancy")),
                "stressed_expectancy": to_float(older.get("stressed_expectancy")), "regime_key": older.get("regime_key"),
                "n": older.get("n"), "source": f"OLDER_VERSION:{older.get('source') or 'UNKNOWN'}"}
    return {}


def held_ideas(store, idea_ids: list[str]) -> dict[str, dict]:
    """{idea_id: {event_id, code, modelled}} of these ideas whose entry inbox rows were all HELD_BACKTEST (read only)."""
    ids = sorted({i for i in idea_ids if i})
    if not ids:
        return {}
    with store.connect() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notification_inbox'").fetchone() is None:
            return {}
        cats = ",".join("?" * len(IDEA_CATEGORIES))
        rows = []
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            rows += conn.execute(f"SELECT rowid, event_id, status, payload_json FROM notification_inbox WHERE category "
                                 f"IN ({cats}) AND COALESCE(test, 0)=0 AND {IDEA_ID_EXPR} IN "   # T-2130: inbox_idea
                                 f"({','.join('?' * len(chunk))})", (*IDEA_CATEGORIES, *chunk)).fetchall()
        rows = [tuple(r)[1:] for r in sorted(rows, key=lambda r: r[0])]
    held: dict[str, dict] = {}
    released: set[str] = set()
    for event_id, status, payload_json in rows:
        try:
            payload = json.loads(payload_json or "{}")
        except ValueError:
            continue
        idea_id = payload.get("idea_id")
        if not idea_id or payload.get("event_type") not in ENTRY_EVENTS:
            continue
        if status != HELD_STATUS:
            released.add(idea_id)
            continue
        gate = payload.get("backtest_gate") if isinstance(payload.get("backtest_gate"), dict) else {}
        held.setdefault(idea_id, {"event_id": event_id, "code": gate.get("code"), "modelled": modelled_cell(gate)})
    return {i: v for i, v in held.items() if i not in released}


# -- pricing one held idea (pure) ------------------------------------------------------------------------------------
def held_row(row: dict, hold: dict, tape, costs_cfg: dict | None, multiplier: float) -> dict:
    """One HELD track row from one LIVE paper-ledger row (dict with paper_ledger columns) and its hold."""
    side = str(row.get("side") or "BUY").upper()
    symbol = row.get("tradingsymbol")
    quote = first_side_quote(tape, symbol, parse_aware(row.get("entry_at")), side, TAPE_WINDOW_S)
    if quote is not None:   # T-3132: the first ask at or after the entry, floored at the card's trigger
        fill, fill_basis = floored_at_trigger(quote["price"], to_float(row.get("card_entry")), side), "TAPE"
    elif row.get("entry_fill_basis") == "ALERT_QUOTE" and to_float(row.get("entry_fill")) is not None:
        fill, fill_basis = to_float(row["entry_fill"]), "ALERT_QUOTE"
    else:
        fill = to_float(row.get("card_entry"))
        fill_basis = "FALLBACK" if fill is not None else None
    status = row.get("status") or "OPEN"
    exit_fill = exit_basis = None
    if status == "CLOSED":
        out = first_side_quote(tape, symbol, parse_aware(row.get("exit_at")), "SELL" if side == "BUY" else "BUY", TAPE_WINDOW_S)
        if out is not None:
            exit_fill, exit_basis = out["price"], "TAPE"
        elif to_float(row.get("exit_fill")) is not None:
            exit_fill, exit_basis = to_float(row["exit_fill"]), "CANDLE"
    gross = costs = net = net_r = stressed = None
    cost_basis = "NOT_MODELLED"
    lot, risk = to_float(row.get("lot_size")), to_float(row.get("risk_points"))
    if (status == "CLOSED" and fill is not None and exit_fill is not None and row.get("kind") == "OPTION"
            and side == "BUY" and lot and lot > 0 and costs_cfg is not None):
        try:
            spread = {"entry": 0.0 if fill_basis in ("TAPE", "ALERT_QUOTE") else None,
                      "exit": 0.0 if exit_basis == "TAPE" else None}
            base = cost_base(row.get("session"))    # T-1593: the session's paper cost basis
            parts = option_costs(fill, exit_fill, lot, costs_cfg, spread, symbol or row.get("symbol"), base,
                                 row.get("entry_at"), row.get("exit_at"))
            if parts["total"] is not None:
                costs = round(float(parts["total"]), 2)
                gross = round((exit_fill - fill) * int(lot), 2)
                net = round(gross - costs, 2)
                stressed = round(net - float(parts["slippage"]) * (multiplier - 1.0), 2)
                net_r = round(net / (risk * int(lot)), 4) if risk else None
                cost_basis = basis_label(f"costs.yaml entry {fill_basis.lower()}, exit {exit_basis.lower()}", base)
            else:
                cost_basis = "COSTS_UNAVAILABLE"
        except Exception as exc:   # a broken cost file never fakes a rupee figure; said in the row
            _log.warning("held_track_costs_unavailable error=%s", type(exc).__name__)
            cost_basis = "COSTS_UNAVAILABLE"
    modelled = hold.get("modelled") or {}
    return {"idea_id": row["idea_id"], "session": row["session"], "track": TRACK, "family": row.get("family"),
            "regime_label": row.get("regime_label") or "UNKNOWN", "kind": row.get("kind"), "side": side,
            "symbol": row.get("symbol"), "tradingsymbol": symbol, "lot_size": lot, "hold_event_id": hold.get("event_id"),
            "hold_code": hold.get("code"), "entry_at": row.get("entry_at"), "card_entry": to_float(row.get("card_entry")),
            "stop": to_float(row.get("stop")), "target_1": to_float(row.get("target_1")), "risk_points": risk,
            "outcome": row.get("outcome") or "OPEN", "status": status, "exit_type": row.get("exit_type"),
            "exit_at": row.get("exit_at"), "entry_fill": fill, "entry_fill_basis": fill_basis, "exit_fill": exit_fill,
            "exit_fill_basis": exit_basis, "gross_rupees_1_lot": gross, "costs_rupees_1_lot": costs,
            "net_rupees_1_lot": net, "net_r": net_r, "stressed_net_rupees_1_lot": stressed, "cost_basis": cost_basis,
            "modelled_expectancy": modelled.get("expectancy"),
            "modelled_stressed_expectancy": modelled.get("stressed_expectancy"),
            "modelled_regime_key": modelled.get("regime_key"), "modelled_n": modelled.get("n"),
            "modelled_source": modelled.get("source")}


def build_rows(ledger_rows: list[dict], held: dict[str, dict], tape, costs_cfg: dict | None,
               multiplier: float) -> list[dict]:
    """HELD rows of one session's LIVE ledger rows (pure given its inputs)."""
    rows = [held_row(r, held[r["idea_id"]], tape, costs_cfg, multiplier) for r in ledger_rows
            if r.get("provenance") == LIVE and r["idea_id"] in held]
    return sorted(rows, key=lambda r: (str(r["entry_at"] or ""), r["idea_id"]))


# -- scoring (pure) --------------------------------------------------------------------------------------------------
def session_t(rows: list[dict]) -> tuple[float | None, int]:
    """Session-clustered t of mean net R (one observation per session: the session's mean), the method of
    backtest/core/stats.py cell_metrics; (None, sessions) below 2 sessions or with no spread."""
    by: dict[str, list[float]] = {}
    for r in rows:
        if to_float(r.get("net_r")) is not None:
            by.setdefault(r["session"], []).append(float(r["net_r"]))
    means = [mean(v) for _, v in sorted(by.items())]
    if len(means) < 2:
        return None, len(means)
    spread = stdev(means)
    return (round(mean(means) / (spread / len(means) ** 0.5), 3) if spread else None), len(means)


def cell(rows: list[dict], rule: dict) -> dict:
    """The block of one family x market type: counts, net rupees per lot after costs, stressed, t, and the manual
    promotion checklist (each check PASS / FAIL / UNKNOWN); the verdict is always HELD (manual promotion only)."""
    priced = [r for r in rows if r["status"] == "CLOSED" and to_float(r.get("net_rupees_1_lot")) is not None]
    nets = [float(r["net_rupees_1_lot"]) for r in priced]
    stressed = [float(r["stressed_net_rupees_1_lot"]) for r in priced if to_float(r.get("stressed_net_rupees_1_lot")) is not None]
    t, sessions = session_t(priced)
    modelled = [float(r["modelled_expectancy"]) for r in rows if to_float(r.get("modelled_expectancy")) is not None]
    modelled_mean = round(mean(modelled), 2) if modelled else None
    forward_mean = round(mean(nets), 2) if nets else None
    min_sessions, min_t = int(rule["min_regime_sessions"]), float(rule["min_session_t"])

    def check(ok: bool | None) -> str:
        return "UNKNOWN" if ok is None else "PASS" if ok else "FAIL"

    checks = {
        "forward_sessions": {"value": sessions, "need": f">= {min_sessions}", "status": check(sessions >= min_sessions)},
        "session_t": {"value": t, "need": f">= {min_t:g}", "status": check(None if t is None else t >= min_t)},
        "stressed_expectancy": {"value": round(mean(stressed), 2) if stressed else None, "need": "> 0",
                                "status": check(None if not stressed else mean(stressed) > 0)},
        "modelled_agrees": {"value": modelled_mean, "need": "same sign as the forward mean (10-year modelled cell)",
                            "status": check(None if modelled_mean is None or forward_mean is None
                                            else (modelled_mean > 0) == (forward_mean > 0))},
    }
    passed = all(c["status"] == "PASS" for c in checks.values())
    return {"ideas": len(rows), "closed_priced": len(priced), "open": sum(r["status"] == "OPEN" for r in rows),
            "sessions": sessions, "net_rupees_1_lot_total": round(sum(nets), 2) if nets else None,
            "net_rupees_1_lot_mean": forward_mean,
            "stressed_net_rupees_1_lot_total": round(sum(stressed), 2) if stressed else None,
            "t1_first": sum(r["outcome"] == "T1_BEFORE_STOP" for r in rows),
            "stop_first": sum(r["outcome"] == "STOP_FIRST" for r in rows),
            "entry_fill_basis": _count(rows, "entry_fill_basis"),
            "exit_fill_basis": _count([r for r in rows if r["status"] == "CLOSED"], "exit_fill_basis"),
            "checks": checks, "verdict": "HELD",
            "promotion": ("all checks pass: put to the owner for a manual decision (ticket + gate + deploy)" if passed
                          else f"stays held: {sessions} of {min_sessions} forward sessions of this market type"
                          + ("" if sessions >= min_sessions else " needed"))}


def _count(rows: list[dict], key: str) -> dict:
    out: dict[str, int] = {}
    for r in rows:
        name = str(r.get(key) or "NONE")
        out[name] = out.get(name, 0) + 1
    return dict(sorted(out.items()))


def score(rows: list[dict], rule: dict) -> dict:
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r.get("family") or "UNKNOWN", r.get("regime_label") or "UNKNOWN"), []).append(r)
    cells = [{"family": f, "market_type": m, **cell(g, rule)} for (f, m), g in sorted(groups.items())]
    return {"cells": cells, "total": cell(rows, rule) if rows else None, "promotion_rule": rule,
            "promotion_rule_source": "config/alert_review.yaml held_track.promotion (manual; quant review 24 Oct 2026)"}


# -- storage ---------------------------------------------------------------------------------------------------------
def write_session(ledger: PaperLedger, session: str, rows: list[dict], tape_status: str | None) -> dict:
    """Replace one session's HELD rows in one transaction (idempotent)."""
    from ideas import clock as clk
    fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()[:16]
    with ledger.connect() as conn:
        conn.executescript(TABLE)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM paper_held_track WHERE session=?", (session,))
        conn.executemany(f"INSERT OR REPLACE INTO paper_held_track ({', '.join(COLUMNS)}) VALUES "
                         f"({', '.join('?' * len(COLUMNS))})", [tuple(r[c] for c in COLUMNS) for r in rows])
        closed = sum(r["status"] == "CLOSED" for r in rows)
        conn.execute("INSERT OR REPLACE INTO paper_held_track_runs (session, built_at, rows, closed, fingerprint, "
                     "tape_status) VALUES (?,?,?,?,?,?)",
                     (session, clk.now().isoformat(), len(rows), closed, fingerprint, tape_status))
    return {"session": session, "rows": len(rows), "closed": closed, "fingerprint": fingerprint}


def run_session(store, ledger: PaperLedger, session: str, ledger_rows: list[dict], tape, tape_status: str | None,
                costs_cfg: dict | None, multiplier: float | None = None) -> dict:
    """Build and store the HELD track of one session from its LIVE ledger rows (the paper_ledger run calls this)."""
    rows = build_rows(ledger_rows, held_ideas(store, [r["idea_id"] for r in ledger_rows]), tape, costs_cfg,
                      stress_multiplier() if multiplier is None else multiplier)
    return write_session(ledger, session, rows, tape_status)


# -- GET views (read only) -------------------------------------------------------------------------------------------
def _envelope(**body) -> dict:
    return {"schema": SCHEMA_VERSION, "label": LABEL, "track": TRACK, "basis": "PAPER", "simulated": True,
            "counterfactual": True, "decision_support_only": True,
            "orders": "none: the held track never places, modifies or cancels an order",
            "live_rule_change": "none: promotion is manual (owner decision, ticket + gate + deploy)", "note": NOTE,
            **body}


def _has_table(conn) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_held_track'").fetchone() is not None


def scores_view(ledger: PaperLedger, rule: dict | None = None) -> dict:
    """GET body: every family x market type cell of the HELD track. Never creates the ledger file or a table."""
    if not ledger.exists():
        return _envelope(status="UNAVAILABLE", reason="the paper ledger has not been built yet")
    with ledger.read() as conn:
        if not _has_table(conn):
            return _envelope(status="UNAVAILABLE", reason="no held track stored yet (nightly batch job paper_ledger)")
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_held_track ORDER BY session, entry_at, idea_id")]
        sessions = [r[0] for r in conn.execute("SELECT session FROM paper_held_track_runs ORDER BY session")]
    return _envelope(status="OK", sessions=sessions, rows=len(rows), **score(rows, rule or promotion_rule()))


def session_view(ledger: PaperLedger, session: str) -> dict:
    """GET body: the HELD rows of one session. Read only."""
    if not ledger.exists():
        return _envelope(status="UNAVAILABLE", session=session, reason="the paper ledger has not been built yet", items=[])
    with ledger.read() as conn:
        if not _has_table(conn):
            return _envelope(status="UNAVAILABLE", session=session, reason="no held track stored yet", items=[])
        run = conn.execute("SELECT * FROM paper_held_track_runs WHERE session=?", (session,)).fetchone()
        rows = [dict(r) for r in conn.execute("SELECT * FROM paper_held_track WHERE session=? ORDER BY entry_at, idea_id",
                                              (session,))]
    if run is None:
        return _envelope(status="UNAVAILABLE", session=session, reason="no held track run for this session", items=[])
    return _envelope(status="OK", session=session, run=dict(run), items=rows)


# -- CLI (report / backfill) -----------------------------------------------------------------------------------------
def live_rows(ledger: PaperLedger, session: str) -> list[dict] | None:
    """The session's LIVE paper-ledger rows, or None when the ledger has no run for it (read only)."""
    if not ledger.exists():
        return None
    with ledger.read() as conn:
        if conn.execute("SELECT 1 FROM paper_ledger_runs WHERE session=?", (session,)).fetchone() is None:
            return None
        return [dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE session=? AND provenance=? "
                                              "ORDER BY entry_at, idea_id", (session, LIVE))]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-1588 held-idea paper track (HELD counterfactual; PAPER / SIMULATED; "
                                                 "never an order, never a verdict change).")
    parser.add_argument("--session", required=True, nargs="+", help="IST session date(s) YYYY-MM-DD")
    parser.add_argument("--db", required=True, help="trading database (read only)")
    parser.add_argument("--ledger", default=None, help="default: <db stem>-paper-ledger.sqlite3 next to --db")
    parser.add_argument("--tapes", nargs="*", default=None, help="quote tape roots (<root>/<session>/...)")
    parser.add_argument("--json", default=None, help="write the rows and the scores to this JSON file")
    parser.add_argument("--no-write", action="store_true", help="report only: do not store the track in the ledger")
    args = parser.parse_args(argv)
    from ideas import session_outcomes
    from ideas.ideas.store import IdeaStore
    db = Path(args.db)
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return 2
    store = IdeaStore(db, LIVE)
    ledger = PaperLedger(Path(args.ledger) if args.ledger else ledger_path(db))
    costs_cfg, multiplier = load_costs_config(), stress_multiplier()
    every: list[dict] = []
    for iso in args.session:
        rows = live_rows(ledger, iso)
        if rows is None:
            print(f"DEFERRED: the paper ledger has no run for {iso}")
            continue
        tape, basis = (session_outcomes.session_tape(date.fromisoformat(iso)) if args.tapes is None
                       else session_outcomes.session_tape(date.fromisoformat(iso), args.tapes))
        held = build_rows(rows, held_ideas(store, [r["idea_id"] for r in rows]), tape, costs_cfg, multiplier)
        if not args.no_write:
            write_session(ledger, iso, held, basis.get("status"))
        every += held
        print(f"held track {iso}: {len(held)} held ideas entered, {sum(r['status'] == 'CLOSED' for r in held)} closed, "
              f"tape {basis.get('status')}")
    scores = score(every, promotion_rule())
    if args.json:
        Path(args.json).write_text(json.dumps({"rows": every, **scores}, indent=1, sort_keys=True, default=str),
                                   encoding="utf-8")
    total = scores["total"] or {}
    print(f"net rupees per lot after costs: {total.get('net_rupees_1_lot_total')} over {total.get('closed_priced')} "
          f"closed priced ideas (stressed {total.get('stressed_net_rupees_1_lot_total')})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
