"""T-3302 (owner decision 12 Nov 2026: "keep only what is required, or discard after, the data that is not needed"): the
after-close job that applies the raw capture retention policy (collector.raw_retention, where the policy and its checks
live) to the live raw days.

    python -m backtest.tools.raw_retention --session 2026-11-26

It adds the keep sources the collector cannot read itself: the option contracts the session's engine signals, ideas and
lane picks named (fetch_signal_contracts.named_contracts, SELECT only) and the positions open or traded that day (the
Trade Tracker's read, T-3023). A day whose sources cannot be read stays whole. The settings are the collector's
(``core/config/signal_engine.yaml`` ``capture.keep_raw_sessions`` / ``capture.near_money_pct``). No Kite call, no order.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from backtest.tools import fetch_signal_contracts as fsc
from backtest.tools import kite_archive as ka


def position_symbols(day: date, client=None) -> set[str] | None:
    """Every symbol a position open on, opened on or closed on ``day`` names (its key and payload); None when the
    Trade Tracker cannot answer (T-3023: its owner's read, shared.contracts.tracker_day_read, never the store file)."""
    from shared.contracts.tracker_day_read import HELD, TrackerDayUnavailable
    try:
        rows = ka.tracker_day(day.isoformat(), client)[HELD]
    except TrackerDayUnavailable:
        return None
    if rows is None:
        return None
    keys = [r.get("position_key") for r in rows]
    payloads = [r.get("payload") for r in rows]
    out: set[str] = set()
    for key, payload in zip(keys, payloads):
        for part in str(key or "").replace("|", ":").split(":"):
            if part.strip():
                out.add(part.strip().upper())
        try:
            body = json.loads(payload or "{}")
        except ValueError:
            continue
        for field in ("tradingsymbol", "symbol"):
            if isinstance(body, dict) and isinstance(body.get(field), str):
                out.add(body[field].upper())
    return out


def sources(day: date, ideas_db: Path = fsc.LIVE_DB, tracker_client=None):
    """(the symbols kept for ``day``, None) or (None, why they cannot be read)."""
    if not Path(ideas_db).is_file():
        return None, f"the ideas store {ideas_db} is missing: the day's signals, ideas and lane picks are unknown"
    try:
        named = set(fsc.named_contracts(Path(ideas_db), day))
    except Exception as exc:
        return None, f"the ideas store could not be read ({type(exc).__name__})"
    positions = position_symbols(day, tracker_client)
    if positions is None:
        return None, "the Trade Tracker could not be read: the day's positions are unknown"
    return named | positions, None


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--session", required=True, help="the session just closed (YYYY-MM-DD)")
    parser.add_argument("--dry-run", action="store_true",
                        help="T-4339: print what retention would reduce and remove; change and record nothing")
    args = parser.parse_args(argv)
    from collector.config import load_config
    from collector.raw_retention import apply
    from shared.contracts.archive_copy import outbox
    cfg = load_config()
    root = Path(ka.DATA) / "market_minds"
    record = apply(root, date.fromisoformat(args.session), cfg.capture.keep_raw_sessions, cfg.capture.near_money_pct,
                   sources, outbox=outbox(), dry_run=args.dry_run)
    if args.dry_run:
        print(json.dumps(record, indent=1, sort_keys=True))
        return 1 if record["failed"] else 0
    message = (f"raw retention: {len(record['reduced'])} day(s) reduced, {len(record['removed'])} day(s) of originals "
               f"removed, {len(record['kept'])} older day(s) kept, {len(record['failed'])} failed")
    for day, why in sorted(record["kept"].items()):
        print(f"  {day}: {why}", flush=True)
    for row in record["failed"]:
        print(f"  {row['day']}: FAILED {row['error']}", flush=True)
    from shared.contracts.batch_result import report
    report(len(record["removed"]) + len(record["reduced"]), len(record["removed"]) + len(record["reduced"]),
           len(record["removed"]) + len(record["reduced"]), detail=message)
    print(message, file=sys.stderr if record["failed"] else sys.stdout, flush=True)
    return 1 if record["failed"] else 0


if __name__ == "__main__":
    sys.exit(run())
