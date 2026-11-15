"""The evening stream list (owner, 7 Nov 2026: "scan those stocks beforehand ... choose best among them as probable
candidates for next day"). Decision support only: it chooses which stocks are recorded, never an idea or an order.

Every live pass of the next session watches the after-close scan's watchlist (ideas/service.py ``watch_set``) and the open
ideas, so what ideas will want tomorrow is already known tonight. The list is those names without options (F&O stocks are
always on the stream), open ideas first, then the scan's best from each side in turn. Measured on 16 sessions (15 Oct-6 Nov
2026): 253 names on average against 487 above the floors, and all 96 stocks that became stock ideas and all 46 that won were
on it (a top-180 by turnover had 58 %). The collector reads the file at start (shared/contracts/evening_stream_list.py) and
falls back to its turnover ranking when the file is missing or was made for another day.

Batch job (config/batches.yaml ``evening_stream_list``, after tomorrow_watchlist):
    python -m ideas.evening_stream_list night --session YYYY-MM-DD
Exit 1 = the scan of that session is not stored yet or the F&O list is unreadable (retried by the back-off); exit 2 =
configuration. Local data only, no Kite call.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterable

import shared.session
from ideas import clock as clk
from shared.contracts import evening_stream_list as contract

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

OPEN_IDEA_WORDS = "An idea is open on this stock"
SCAN_WORDS = "On this evening's scan"


def ordered_names(scan: dict, open_symbols: Iterable[str], fno: set[str]) -> list[str]:
    """Open ideas first (their stops and targets need every bar), then the scan's watchlist, best first from each side in
    turn: when the socket is short of room the end of the list goes first. F&O stocks are left out (always streamed)."""
    watch = list(scan.get("watchlist") or [])
    buys = int((scan.get("all_candidates") or {}).get("buy") or 0)
    buy, sell = watch[:buys], watch[buys:]
    turns = [side[i] for i in range(max(len(buy), len(sell))) for side in (buy, sell) if i < len(side)]
    names: dict[str, None] = {}
    for symbol in [*sorted(open_symbols), *turns]:
        if symbol.upper() not in fno:
            names[symbol] = None
    return list(names)


def setup_row(symbol: str, bars: list, params: dict) -> dict:
    """Why the scan would hold this stock, from its stored closes: the nearest setup's side, level and reasons in words."""
    from ideas.ideas.equity import daily_contexts, find_setups
    if not bars:
        return {"why": SCAN_WORDS}
    ctx = daily_contexts(symbol, list(bars), lookback=int(params["equity"]["breakout"]["lookback_sessions"]))[-1]
    setups = find_setups(ctx, params)
    if not setups:
        return {"why": SCAN_WORDS}
    best = min(setups, key=lambda s: s.distance_atr)
    away = abs(best.trigger - ctx.close) / ctx.close * 100 if ctx.close else 0.0
    words = "upside" if best.side == "BUY" else "downside"
    return {"side": best.side, "family": best.family, "trigger": best.trigger,
            "why": f"{away:.1f}% from its {words} level {best.trigger:,.2f}: " + "; ".join(best.reasons[:2])}


def build(scan: dict, open_symbols: set[str], fno: set[str], bars_of: Callable[[str], list], params: dict,
          now: datetime, target: date) -> dict:
    rows = []
    for symbol in ordered_names(scan, open_symbols, fno):
        row = {"symbol": symbol, **setup_row(symbol, bars_of(symbol), params)}
        if symbol in open_symbols:
            row["why"] = OPEN_IDEA_WORDS if row["why"] == SCAN_WORDS else f"{OPEN_IDEA_WORDS}. {row['why']}"
        rows.append(row)
    return {"target_session": target.isoformat(), "built_from": str(scan.get("as_of")), "scan_id": scan.get("scan_id"),
            "built_at": now.isoformat(timespec="seconds"), "count": len(rows), "names": rows}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="The evening stream list (no Kite call; never an order).")
    parser.add_argument("action", choices=("night",))
    parser.add_argument("--session", required=True, help="IST session date YYYY-MM-DD that just closed")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH)")
    args = parser.parse_args(argv)
    from ideas.config import trading_db_path
    from shared.contracts.ideas_params import load_params
    from ideas.ideas.store import IdeaStore
    from ideas.paper_ledger import report_job
    from ideas.tomorrow_watchlist import fno_names
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr, flush=True)
        return 2
    try:
        params = load_params()
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(f"CONFIG: ideas.yaml unreadable ({type(exc).__name__}: {exc})", file=sys.stderr, flush=True)
        return 2
    session = date.fromisoformat(args.session)
    store = IdeaStore(db, "LIVE")   # read use only
    scan = store.latest_scan()
    if not scan or scan.get("as_of") != session.isoformat():
        print(f"the {session} scan is not stored yet (newest: {(scan or {}).get('as_of')}); try again later",
              file=sys.stderr, flush=True)
        return 1
    fno = fno_names()
    if fno is None:
        print("the F&O list could not be read; try again later", file=sys.stderr, flush=True)
        return 1
    open_symbols = {i["symbol"] for i in store.ideas("ACTIVE", 5000, None, False, 0, "none") if i.get("kind") != "OPTION"}
    body = build(scan, open_symbols, fno, store.daily_bars, params, clk.now(), shared.session.next_session(session))
    contract.write(contract.data_dir(), body)
    detail = f"evening stream list for {body['target_session']}: {body['count']} stocks from the {session} scan"
    report_job(1, 1, 1, detail=detail)
    print(detail)
    return 0


if __name__ == "__main__":
    sys.exit(main())
