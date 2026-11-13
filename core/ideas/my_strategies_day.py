"""T-3144 (owner, 6 Nov 2026): the end-of-day comparison, three sides of one session, stored per session so settings can be tuned further:
My strategies, the system's other paper trades, and the owner's own trades.

The two paper sides are the one paper ledger's rows: the same recorded prices, the same costs, the same rule of what counts (a recorded
quote; a modelled fill is counted apart, never in a result). The owner's side is his real fills, labelled so, net as the Trade Tracker
reports it, per his own quantity: never added to the paper figures. Owner only (front door and the route's mark).

Per setup: each signal, taken or missed (same contract traded by the owner that day), the entry and exit difference and the P&L of each.
Then the owner's trades no setup signalled, and which side caught what the others missed. T-3233: each night also stores every live
setup's grade, re-read from its whole forward record joined to its backtest grade (my_strategies.grade_now). An after-close job, after paper_ledger
(batches.yaml my_strategies_day), writes into the paper-ledger file. Nothing here decides anything. No order path; no Kite call.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from ideas import clock as clk, paper_scores
from ideas.ideas import my_strategies as my
from ideas.paper_ledger import PaperLedger, ledger_path, report_job
from shared.contracts.provenance import counts_as_paper_proof

EXIT_CONFIG_ERROR = 2
OWNER_LABEL = "Real fills, from your trades; net as the Trade Tracker reports it, for your quantity"
PAPER_LABEL = "Paper, one lot: the same recorded prices and costs on both paper sides"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS my_strategy_day (
  session TEXT PRIMARY KEY, computed_at TEXT NOT NULL, tracker_reason TEXT, body_json TEXT NOT NULL);
"""


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _priced(row: dict) -> bool:
    return (row.get("provenance") == paper_scores.LIVE and row.get("net_r") is not None and row.get("net_rupees_1_lot") is not None
            and counts_as_paper_proof(paper_scores.proof_provenance(row)))


def _side(rows: list[dict]) -> dict:
    """One paper side's figures: counted rows only; the rest apart."""
    live = [r for r in rows if r.get("provenance") == paper_scores.LIVE]
    kept = [r for r in live if _priced(r)]
    wins = sum(1 for r in kept if r["net_r"] > 0)
    return {"trades": len(kept), "wins": wins, "win_pct": round(100 * wins / len(kept), 1) if kept else None,
            "mean_net_r": round(sum(r["net_r"] for r in kept) / len(kept), 3) if kept else None,
            "net_rupees_1_lot": round(sum(r["net_rupees_1_lot"] for r in kept)) if kept else None,
            "not_counted": len(live) - len(kept), "label": PAPER_LABEL}


def _owner_side(trades: list[dict]) -> dict:
    nets = [t["net"] for t in trades if t.get("net") is not None]
    wins = sum(1 for n in nets if n > 0)
    return {"trades": len(trades), "wins": wins, "win_pct": round(100 * wins / len(nets), 1) if nets else None,
            "net_rupees": round(sum(nets)) if nets else None, "not_known": len(trades) - len(nets), "label": OWNER_LABEL}


def owner_trade(item: dict) -> dict:
    """One closed leg of the Trade Tracker's closed-trades read, in this report's shape."""
    return {"tradingsymbol": str(item.get("tradingsymbol") or "").upper(), "underlying": item.get("underlying"),
            "side": item.get("side"), "entry_at": item.get("entry_at"), "exit_at": item.get("exit_at"),
            "entry": _num(item.get("entry_price") if item.get("entry_price") is not None else item.get("avg_price")), "exit": _num(item.get("exit_price")),
            "net": _num(item.get("net_pnl"))}


def _signal(row: dict, owner: list[dict]) -> dict:
    symbol = str(row.get("tradingsymbol") or "").upper()
    mine = [t for t in owner if t["tradingsymbol"] and t["tradingsymbol"] == symbol]
    out = {"idea_id": row.get("idea_id"), "tradingsymbol": row.get("tradingsymbol"), "symbol": row.get("symbol"), "entry_at": row.get("entry_at"),
           "exit_at": row.get("exit_at"), "exit_type": row.get("exit_type"), "entry": _num(row.get("entry_fill")), "exit": _num(row.get("exit_fill")),
           "counted": _priced(row), "net_r": _num(row.get("net_r")), "net_rupees_1_lot": _num(row.get("net_rupees_1_lot")),
           "taken": bool(mine), "owner": []}
    for t in mine:
        out["owner"].append({**t, "entry_diff": round(t["entry"] - out["entry"], 2) if t["entry"] is not None and out["entry"] is not None else None,
                             "exit_diff": round(t["exit"] - out["exit"], 2) if t["exit"] is not None and out["exit"] is not None else None})
    return out


def compare(session: str, rows: list[dict], owner: list[dict] | None, names: dict[str, str], tracker_reason: str | None = None) -> dict:
    """The stored body. Pure. ``rows``: the session's paper-ledger rows; ``owner``: owner_trade rows, None when the Tracker could not say;
    ``names``: family -> the setup's name."""
    mine_rows = [r for r in rows if my.is_mine(r.get("family"))]
    system_rows = [r for r in rows if not my.is_mine(r.get("family"))]
    people = owner or []
    contracts = lambda items: {str(r.get("tradingsymbol") or "").upper() for r in items if r.get("tradingsymbol")}  # noqa: E731
    mine_set, system_set, owner_set = contracts(mine_rows), contracts(system_rows), contracts(people)
    per = []
    for family in sorted({*names, *(r["family"] for r in mine_rows)}):
        own = [r for r in mine_rows if r["family"] == family]
        signals = [_signal(r, people) for r in own]
        per.append({"family": family, "name": names.get(family, family), **_side(own), "signals": signals,
                    "taken": sum(1 for s in signals if s["taken"]), "missed": sum(1 for s in signals if not s["taken"])})
    return {"session": session, "sides": {"my_strategies": _side(mine_rows), "system": _side(system_rows),
                                          "owner": _owner_side(people) if owner is not None else None},
            "tracker_reason": tracker_reason, "strategies": per,
            "overlap": {"my_and_system": sorted(mine_set & system_set), "my_and_owner": sorted(mine_set & owner_set),
                        "system_and_owner": sorted(system_set & owner_set), "all_three": sorted(mine_set & system_set & owner_set)},
            "caught_only_by": {"my_strategies": sorted(mine_set - system_set - owner_set), "system": sorted(system_set - mine_set - owner_set),
                               "owner": sorted(owner_set - mine_set - system_set)},
            "owner_not_signalled": [t for t in people if t["tradingsymbol"] not in mine_set]}


def write_day(ledger: PaperLedger, session: str, body: dict, at: datetime) -> None:
    with ledger.connect() as conn:
        conn.executescript(_SCHEMA)
        conn.execute("INSERT OR REPLACE INTO my_strategy_day (session, computed_at, tracker_reason, body_json) VALUES (?,?,?,?)",
                     (session, at.isoformat(), body.get("tracker_reason"), json.dumps(body, separators=(",", ":"), default=str)))


def read_day(ledger: PaperLedger, session: str | None = None) -> dict:
    """The stored comparison of ``session``, or the latest, with the sessions held. {'session': None} before the first night."""
    if not ledger.exists():
        return {"session": None, "sessions": []}
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='my_strategy_day'").fetchone():
            return {"session": None, "sessions": []}
        days = [r[0] for r in conn.execute("SELECT session FROM my_strategy_day ORDER BY session DESC LIMIT 60")]
        pick = session or (days[0] if days else None)
        row = conn.execute("SELECT computed_at, body_json FROM my_strategy_day WHERE session=?", (pick,)).fetchone() if pick else None
    if row is None:
        return {"session": None, "sessions": days}
    return {**json.loads(row["body_json"]), "computed_at": row["computed_at"], "sessions": days}


def ledger_rows(ledger: PaperLedger) -> list[dict]:
    """Every My strategy row of the ledger, all sessions (each setup's whole forward record); none before its first night."""
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE family LIKE ?", (f"{my.FAMILY_PREFIX}%",))]


def grades(settings: my.Settings, rows: list[dict]) -> dict[str, dict]:
    """T-3233: each live setup's grade re-read from its whole forward record joined to its backtest grade, stored with the night's
    comparison. Pure. {family: grade_now(...)}"""
    forward = my.forward_results(rows)
    return {s.family: my.grade_now(s, forward.get(s.family)) for s in settings.strategies}


def _session_rows(ledger: PaperLedger, session: str) -> list[dict]:
    with ledger.read() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM paper_ledger WHERE session=?", (session,))]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-3144 end-of-day: My strategies, system paper trades, owner's trades (never an order).")
    parser.add_argument("--session", required=True, help="IST session date YYYY-MM-DD")
    parser.add_argument("--db", default=None, help="trading database (default: as the paper ledger)")
    args = parser.parse_args(argv)
    session = date.fromisoformat(args.session).isoformat()
    from ideas.config import trading_db_path
    db = Path(args.db) if args.db else trading_db_path()
    ledger = PaperLedger(ledger_path(db))
    if not ledger.exists():
        print(f"CONFIG: paper ledger not found beside {db}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    from ideas.personal_summary_router import fetch_past_day
    body, reason = asyncio.run(fetch_past_day(os.environ.get("TRADE_TRACKER_URL"), session))
    items = body.get("items") if isinstance(body, dict) else None
    owner = [owner_trade(i) for i in items if isinstance(i, dict)] if isinstance(items, list) else None
    settings = my.load()
    names = {s.family: s.name for s in settings.strategies}
    report = compare(session, _session_rows(ledger, session), owner, names, reason)
    report["grades"] = grades(settings, ledger_rows(ledger))   # T-3233: the night's grade per setup, the dated record of it
    write_day(ledger, session, report, clk.now())   # T-3426: on the engine path now (priority_list reads grades): the one clock
    n = sum(len(s["signals"]) for s in report["strategies"])
    detail = f"my strategies day {session}: {n} signals, {report['sides']['system']['trades']} system paper trades, " + (
        f"{len(owner)} of your trades" if owner is not None else f"your trades unknown ({reason})") + (
        f", {sum(1 for g in report['grades'].values() if g['moved'])} grades moved by the forward record")
    report_job(1, 1, 1, detail=detail)
    print(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
