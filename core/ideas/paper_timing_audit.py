"""Detached-snapshot audit for T-4361. Legacy fills are never executable results."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

from quote_tape import first_side_quote
from ideas import clock, paper_capital, reward_risk
from ideas.paper_ledger import LIVE, PaperLedger, net_of
from ideas.storage import Repository
from shared.contracts.numeric import to_float

# Reproduce the stored alert inventory, which uses current severity and first fire.
# First fire is producer evidence, not proof of display or alert delivery.
ENTRY_ALERTS = """
    SELECT session, idea_id, first_fired_at FROM alerts
    WHERE session BETWEEN ? AND ? AND entry = 1 AND severity IN ('action', 'critical')
      AND test = 0 AND COALESCE(idea_id, '') <> ''
"""


def first_fires(alerts):
    first = {}
    for session, idea_id, raw in alerts:
        key = session, idea_id
        at = clock.parse_aware(raw)
        if key not in first or (at is not None and (first[key] is None or at < first[key])):
            first[key] = at
    return first


def timing_reason(row, fired_at, delay):
    if fired_at is None:
        return "MISSING_ALERT_TIMESTAMP"
    entered = clock.parse_aware(row.get("entry_at"))
    if entered is None:
        return "MISSING_ENTRY_TIMESTAMP"
    if entered < fired_at + timedelta(seconds=delay):
        return "BEFORE_ALERT_OR_DELAY"
    if row.get("entry_fill_basis") not in ("TAPE", "ALERT_QUOTE"):
        return "NO_TIMESTAMPED_SIDE_QUOTE"
    quoted = clock.parse_aware(row.get("entry_quote_at"))
    if quoted is None or quoted != entered:
        return "QUOTE_TIME_DIFFERS_FROM_ENTRY"
    return "TIMING_SCREEN_ONLY"


def timing_screen(rows, first, delays):
    counts = {delay: Counter() for delay in delays}
    leads = []
    for row in rows:
        key = row["session"], row["idea_id"]
        fired_at = first.get(key)
        entered = clock.parse_aware(row.get("entry_at"))
        if entered is not None and fired_at is not None:
            leads.append((fired_at - entered).total_seconds())
        for delay, reasons in counts.items():
            reason = timing_reason(row, fired_at, delay) if key in first else "NO_ENTRY_ALERT"
            reasons[reason] += 1
    return {
        "by_delay_seconds": {delay: dict(reasons) for delay, reasons in counts.items()},
        "matched_rows": sum((r["session"], r["idea_id"]) in first for r in rows),
        "matched_scored_rows": sum(r.get("net_r") is not None and (r["session"], r["idea_id"]) in first for r in rows),
        "median_alert_minus_entry_seconds": median(leads) if leads else None,
        "recorded_fill_bases": dict(Counter(r.get("entry_fill_basis") or "MISSING" for r in rows)),
    }


# Execution-aware replay of stored long-option rows (REPLAY / SIMULATED, never an order). Entry: the first recorded ask at or
# after the first actionable fire plus a manual delay (the ledger's own first_side_quote); exit: a recorded bid. Every row ends
# in one status, so an unfilled idea is counted apart and never becomes a win or a loss: FILLED_CLOSED, FILLED_OPEN (marked at
# the last bid, never booked), NO_ALERT, NO_QUOTE, STALE_QUOTE, TARGET_REACHED, INVALIDATED, ENTRY_CHASED, RR_DESTROYED
# (only when a minimum reward-to-risk is given), NO_LEVELS, NOT_MODELLED (stocks have no quote tape; written options need
# margin). A bid at or under the stop exits at that bid (stop first); a gap exits at the bid seen, not the stop level.
MAX_ASK_WAIT_S, MAX_QUOTE_GAP_S, MAX_ENTRY_DRIFT_PCT = 60, 30, 5.0   # UNCALIBRATED research values
FILLED = ("FILLED_CLOSED", "FILLED_OPEN")


def _positive(value):
    number = to_float(value)
    return number if number is not None and number > 0 else None


def entry_decision(row, tape, fired_at, delay, max_drift_pct=MAX_ENTRY_DRIFT_PCT, min_rr=None, max_gap_s=MAX_QUOTE_GAP_S):
    if row.get("kind") != "OPTION" or str(row.get("side") or "BUY").upper() != "BUY":
        return {"status": "NOT_MODELLED"}
    if fired_at is None:
        return {"status": "NO_ALERT"}
    planned, stop, target = (_positive(row.get(k)) for k in ("card_entry", "stop", "target_1"))
    if planned is None or stop is None or target is None or not stop < planned < target:
        return {"status": "NO_LEVELS"}
    start = fired_at + timedelta(seconds=delay)
    found = first_side_quote(tape, row.get("tradingsymbol"), start, "BUY", MAX_ASK_WAIT_S)
    if found is None:
        return {"status": "NO_QUOTE"}
    ask, quoted = found["price"], clock.parse_aware(found["at"])
    gap = (quoted - start).total_seconds()
    if gap > max_gap_s:
        return {"status": "STALE_QUOTE", "gap_s": gap}
    for status, failed in (("TARGET_REACHED", ask >= target), ("INVALIDATED", ask <= stop),
                           ("ENTRY_CHASED", ask > planned * (1 + max_drift_pct / 100)),
                           ("RR_DESTROYED", min_rr is not None and (reward_risk.value(ask, stop, [target], "t1") or 0) < min_rr)):
        if failed:
            return {"status": status, "ask": ask}
    return {"status": "FILLED", "ask": ask, "at": quoted}


def exit_walk(row, tape, filled_at, recorded_exit, session_end):
    """The first recorded bid at or under the stop, else at or over the target, else the last bid up to the row's recorded exit
    (none recorded: the position stays open at the last bid). ``marks``: one bid a minute, for the portfolio valuation."""
    stop, target = _positive(row.get("stop")), _positive(row.get("target_1"))
    marks, last = [], None
    for quote in tape.quotes_between(row.get("tradingsymbol"), filled_at, min(recorded_exit or session_end, session_end)):
        bid = _positive((quote.get("leg") or {}).get("bidprice"))
        if bid is None:
            continue
        at = datetime.fromisoformat(quote["replay"]["recorded_at"])
        last = {"bid": bid, "at": at}
        if not marks or at - marks[-1][0] >= timedelta(minutes=1):
            marks.append((at, bid))
        if bid <= stop or bid >= target:
            return {**last, "exit_type": "STOP" if bid <= stop else "TARGET", "marks": marks}
    if last is None:
        return {"exit_type": "NO_BID", "marks": marks}
    return {**last, "exit_type": "RECORDED_EXIT" if recorded_exit else "OPEN", "marks": marks}


def replay_row(row, tape, fired_at, delay, costs_cfg, base, session_end, **limits):
    """One row at one delay: its status and, when filled and closed, the after-cost rupees of one lot (the one cost function)."""
    decision = entry_decision(row, tape, fired_at, delay, **limits)
    out = {"idea_id": row.get("idea_id"), "session": row.get("session"), "delay_s": delay, "status": decision["status"]}
    if decision["status"] != "FILLED":
        return out
    ask, filled_at, lot = decision["ask"], decision["at"], float(row.get("lot_size") or 0)
    leave = exit_walk(row, tape, filled_at, clock.parse_aware(row.get("exit_at")), session_end)
    out.update({"entry_fill": ask, "entry_at": filled_at, "exit_type": leave["exit_type"], "lot": lot, "marks": leave["marks"]})
    if leave["exit_type"] in ("NO_BID", "OPEN"):
        out["status"] = "FILLED_OPEN"
        return out
    risk = ask - _positive(row.get("stop"))
    net = net_of(ask, leave["bid"], lot, costs_cfg, base, True, True, row.get("tradingsymbol"), risk=risk, at_entry=filled_at,
                 at_exit=leave["at"], stop_exit="STOP_HIT" if leave["exit_type"] == "STOP" else None)
    out.update({"status": "FILLED_CLOSED", "exit_at": leave["at"], "net_rupees_1_lot": net["net_rupees"], "net_r": net["net_r"], "risk_points": risk})
    return out


def drawdown(results):
    """Peak-to-trough drawdown in rupees of one lot per idea, marked to the recorded bid each minute: booked net of closed
    positions plus (bid - entry ask) x lot of the open ones. Open positions never disappear; costs of an open one are not yet
    booked. None when nothing was filled."""
    events = []
    for r in results:
        if r["status"] not in FILLED:
            continue
        booked_at = r.get("exit_at")
        for at, bid in r["marks"]:
            if booked_at is None or at < booked_at:
                events.append((at, r["idea_id"], (bid - r["entry_fill"]) * r["lot"]))
        if booked_at is not None:
            events.append((booked_at, r["idea_id"], r["net_rupees_1_lot"] or 0.0))
    if not events:
        return None
    latest, peak, worst = {}, 0.0, 0.0
    for _, idea, value in sorted(events, key=lambda e: e[:2]):
        latest[idea] = value
        total = sum(latest.values())
        peak, worst = max(peak, total), min(worst, total - peak)
    return round(worst, 2)


def summarise(results):
    """Counts by status, the after-cost score of the filled-and-closed rows only, and the marked drawdown."""
    counts = Counter(r["status"] for r in results)
    rupees = [r["net_rupees_1_lot"] for r in results if r["status"] == "FILLED_CLOSED" and r.get("net_rupees_1_lot") is not None]
    loss = -sum(x for x in rupees if x < 0)
    return {"rows": len(results), "by_status": dict(sorted(counts.items())), "closed": len(rupees),
            "wins": sum(x > 0 for x in rupees), "net_rupees_1_lot": round(sum(rupees), 2) if rupees else None,
            "profit_factor": round(sum(x for x in rupees if x > 0) / loss, 4) if loss else None,
            "marked_max_drawdown_rupees": drawdown(results),
            "executable_rate": round(sum(counts[s] for s in FILLED) / len(results), 4) if results else None}


def capital_rows(rows, results):
    """Filled-and-closed results as ledger-shaped rows, so paper_capital.replay sizes them under its own rules (risk budget,
    cash, heat cap, daily loss limit) from the executable entry and exit instead of the legacy fill."""
    by_key = {(r["session"], r["idea_id"]): r for r in rows}
    return [{**by_key[(r["session"], r["idea_id"])], "status": "CLOSED", "entry_fill": r["entry_fill"],
             "entry_at": r["entry_at"].isoformat(), "exit_at": r["exit_at"].isoformat(), "risk_points": r["risk_points"],
             "net_rupees_1_lot": r["net_rupees_1_lot"], "net_r": r["net_r"]}
            for r in results if r["status"] == "FILLED_CLOSED" and r.get("net_rupees_1_lot") is not None]


def by_delay(rows, tape_for, fires, costs_for, delays, capital=None, **limits):
    """Summary per manual delay. ``tape_for(session)`` -> tape or None; ``fires`` {(session, idea_id): first fire};
    ``costs_for(session)`` -> (costs_cfg, base); ``capital`` also sizes the fills on that capital. No tape gives NO_QUOTE (an option) or NOT_MODELLED, never a skipped row."""
    out = {}
    for delay in delays:
        results = []
        for row in rows:
            tape = tape_for(row["session"])
            if tape is None:
                status = "NO_QUOTE" if row.get("kind") == "OPTION" else "NOT_MODELLED"
                results.append({"idea_id": row["idea_id"], "session": row["session"], "delay_s": delay, "status": status})
                continue
            costs_cfg, base = costs_for(row["session"])
            end = clock.parse_aware(f"{row['session']}T15:30:00+05:30")
            results.append(replay_row(row, tape, fires.get((row["session"], row["idea_id"])), delay, costs_cfg, base, end, **limits))
        out[delay] = summarise(results)
        if capital:
            cfg = paper_capital.settings()
            out[delay]["capital"] = {rule: paper_capital.replay(capital_rows(rows, results), capital, cfg, rule)["total"]
                                     for rule in (paper_capital.STRICT, paper_capital.ONE_LOT)}
    return out


def scores(rows):
    by_kind = {}
    for kind in sorted({r["kind"] or "UNKNOWN" for r in rows}):
        values = [r["net_r"] for r in rows if (r["kind"] or "UNKNOWN") == kind and r["net_r"] is not None]
        loss = -sum(x for x in values if x < 0)
        by_kind[kind] = {
            "scored": len(values), "wins": sum(x > 0 for x in values),
            "mean_net_r": sum(values) / len(values) if values else None,
            "profit_factor_r": sum(x for x in values if x > 0) / loss if loss else None,
        }
    return by_kind


def audit(ledger_path, ideas_path, capital, check_session, delays):
    cfg = paper_capital.settings()
    with PaperLedger(ledger_path).read() as conn:
        sessions, rows = paper_capital.window(conn, int(cfg["sessions"]))
        all_rows = [dict(row) for row in conn.execute("SELECT * FROM paper_ledger WHERE provenance = ?", (LIVE,))]
        runs = conn.execute("SELECT COUNT(*) FROM paper_ledger_runs").fetchone()[0]
        outcome_rows = conn.execute(
            "SELECT session, idea_id, state FROM idea_outcome_records WHERE session BETWEEN ? AND ?",
            (sessions[0], sessions[-1]),
        ).fetchall() if sessions else []
        check_run = conn.execute("SELECT 1 FROM paper_ledger_runs WHERE session = ?", (check_session,)).fetchone()
    if not sessions:
        raise ValueError("snapshot has no live paper sessions")
    with Repository(ideas_path).connect() as conn:
        alerts = conn.execute(ENTRY_ALERTS, (sessions[0], sessions[-1])).fetchall()
        check_alerts = conn.execute("SELECT COUNT(*) FROM alerts WHERE session = ?", (check_session,)).fetchone()[0]
        check_outcomes = conn.execute("SELECT COUNT(*) FROM idea_outcomes WHERE session = ?", (check_session,)).fetchone()[0]
    first = first_fires(alerts)
    paper_keys = {(r["session"], r["idea_id"]) for r in rows}
    unmatched = first.keys() - paper_keys
    outcome_states = {(session, idea_id): state for session, idea_id, state in outcome_rows}
    unmatched_states = Counter(outcome_states.get(key) or "NO_OUTCOME_RECORD" for key in unmatched)
    matched = [row for row in rows if (row["session"], row["idea_id"]) in first]
    shortlist = paper_capital._pullback_shortlist(rows, 3)
    scored_shortlist = [r for r in shortlist if r["net_r"] is not None]
    return {
        "schema": "paper_timing_audit/1",
        "executable_performance": "NOT AVAILABLE",
        "session_check": {"session": check_session, "ledger_run": bool(check_run),
                          "alerts_any_kind": check_alerts, "persisted_idea_outcomes": check_outcomes},
        "live_ledger": {"rows": len(all_rows), "sessions": len({r["session"] for r in all_rows}),
                        "ledger_run_dates": runs, "legacy_scores": scores(all_rows)},
        "capital_window": {"sessions": sessions, "rows": len(rows), "capital_rupees": capital,
                           "risk_budget_rupees": paper_capital.risk_budget_rupees(capital, cfg)},
        "alert_reconciliation": {"alert_rows": len(alerts), "unique_session_ideas": len(first),
                                 "matched": len(first.keys() & paper_keys),
                                 "unmatched": len(unmatched), "unmatched_states": dict(sorted(unmatched_states.items())),
                                 "legacy_scores": scores(matched)},
        "legacy_replay": paper_capital.replay(rows, capital, cfg)["total"],
        "legacy_shortlist": paper_capital.replay(shortlist, capital, cfg)["total"],
        "baseline_timing": timing_screen(rows, first, delays),
        "shortlist_timing": timing_screen(shortlist, first, delays),
        "scored_shortlist_timing": timing_screen(scored_shortlist, first, delays),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger-copy", type=Path, required=True)
    parser.add_argument("--ideas-copy", type=Path, required=True)
    parser.add_argument("--capital", type=float, required=True)
    parser.add_argument("--check-session", required=True)
    parser.add_argument("--delays", type=int, nargs="+", required=True, metavar="SECONDS")
    args = parser.parse_args()
    if any(delay < 0 for delay in args.delays):
        parser.error("delays must be nonnegative")
    for path in (args.ledger_copy, args.ideas_copy):
        if not path.is_file():
            parser.error(f"missing snapshot copy: {path}")
    print(json.dumps(audit(args.ledger_copy, args.ideas_copy, args.capital, args.check_session, args.delays), indent=2))


if __name__ == "__main__":
    main()
