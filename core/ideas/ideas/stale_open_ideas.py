"""T-3223: a dry run over the stored open option ideas of earlier sessions: what the slow pass's own-levels walk
(IdeaStore.own_levels_open ``before``, ideas/own_levels.py) will do with each, from the stored record alone.

    docker exec marketmind-prod-ideas sh -c "cd /opt/core && python -m ideas.ideas.stale_open_ideas"

One line per idea: the symbol, family, contract, the session it opened, its last stored event and the end the walk will
give it by the one lifecycle (lifecycle.plan_exit): flat by the plan exit of its entry session (the close of the last
bar that ended by it, or, when its last stored event is already after that plan exit, the first price after it), a plan
held overnight or for sessions at its own exit, and a contract past its expiry that no bar read can reach any more.
Reads the database, writes nothing, sends nothing, no Kite call. ``--all`` adds the open stock ideas of earlier sessions.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from ideas.ideas.lifecycle import HOLD_TO_NEXT_OPEN, HOLD_UNTIL, plan_exit_time
from shared.session import IST


def _last_event(row: dict) -> tuple[str, datetime | None]:
    events = row.get("events") or []
    if not events:
        return "no event", None
    last = events[-1]
    try:
        at = datetime.fromisoformat(str(last.get("at"))).astimezone(IST)
    except (TypeError, ValueError):
        return str(last.get("type")), None
    return str(last.get("type")), at


def planned_end(row: dict, today: date, params: dict) -> str:
    """The end the own-levels walk will record for one stored open idea, in words (stored fields only)."""
    if row.get("kind") != "OPTION":
        return "walks its stored stop, target and session time limit (lifecycle.close_session_equity)"
    contract = row.get("contract") if isinstance(row.get("contract"), dict) else {}
    state = row.get("exit_state") if isinstance(row.get("exit_state"), dict) else {}
    kind, last_at = _last_event(row)
    try:
        expiry = date.fromisoformat(str(contract.get("expiry")))
    except ValueError:
        return "contract expiry unreadable: the walk skips it (nothing is ended on a guess)"
    if expiry < today:
        return (f"contract expired {expiry.isoformat()}: its bars can no longer be read, so the walk cannot end it; "
                "needs a ticket")
    if state.get(HOLD_TO_NEXT_OPEN):
        return "plan held to the next open: closes at the first bar of the session after it opened"
    if state.get(HOLD_UNTIL):
        return f"plan held until {state[HOLD_UNTIL]}: closes by that session's plan exit"
    try:
        opened = date.fromisoformat(str(row.get("opened_session")))
    except ValueError:
        return "opening session unreadable: the walk skips it"
    cut_t = plan_exit_time(params, opened)
    if cut_t is None:
        return "no plan exit on its entry session (the default plan carries): walks its stop and targets"
    cut = datetime.combine(opened, cut_t, IST)
    if last_at is not None and last_at > cut:
        return (f"plan exit {cut:%d %b %H:%M} passed before its last event ({kind} {last_at:%d %b %H:%M}): "
                "TIME_EXIT at the first price after it (the next session's first bar)")
    return f"TIME_EXIT at its plan exit {cut:%d %b %H:%M}, at the close of the last bar that ended by it"


def report(store, today: date, params: dict, include_equity: bool = False) -> list[str]:
    rows = [r for r in store.own_levels_open(before=today) if include_equity or r.get("kind") == "OPTION"]
    rows = [r for r in rows if str(r.get("opened_session")) < today.isoformat()]
    lines = [f"open ideas of sessions before {today.isoformat()} the slow pass will walk: {len(rows)} (dry run, nothing written)"]
    for r in sorted(rows, key=lambda x: (str(x.get("opened_session")), str(x.get("symbol")))):
        contract = r.get("contract") if isinstance(r.get("contract"), dict) else {}
        kind, at = _last_event(r)
        lines.append(f"{r.get('opened_session')} {r.get('symbol')} {r.get('family')} "
                     f"{contract.get('tradingsymbol') or r.get('kind')} last {kind}"
                     f"{f' {at:%d %b %H:%M}' if at else ''} -> {planned_end(r, today, params)}")
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-3223 dry run: stale open ideas and the end the walk gives them.")
    parser.add_argument("--db", default=None, help="trading database (default: the ideas service's)")
    parser.add_argument("--today", default=None, help="IST session date YYYY-MM-DD (default: today IST)")
    parser.add_argument("--all", action="store_true", help="also the open stock ideas of earlier sessions")
    args = parser.parse_args(argv)
    from ideas import clock as clk
    from ideas.config import trading_db_path
    from shared.contracts.ideas_params import load_params
    from ideas.ideas.store import IdeaStore
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr)
        return 2
    today = date.fromisoformat(args.today) if args.today else clk.now().astimezone(IST).date()
    for line in report(IdeaStore(db, "LIVE"), today, load_params(), args.all):   # read use only
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
