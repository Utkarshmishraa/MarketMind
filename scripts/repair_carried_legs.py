#!/usr/bin/env python3
"""T-407 / T-405: audited repair of carried personal legs in the Tracker DB (one record per carried leg).

DRY RUN by default: reads the Tracker DB and the server's captured broker fills READ-ONLY (sqlite `mode=ro`), prints a
before/after table per record and the plan checksum, and writes the JSON plan under the state-backups folder. Nothing
in either database is changed.

    python scripts/repair_carried_legs.py
    python scripts/repair_carried_legs.py --apply --plan <plan.json>

A delivery (CNC) sale from holdings stored as a short (T-2389) is not repaired here: the Tracker converts it itself,
and the manual fallback runs inside the trades container (python -m trade_tracker.holdings_sale_repair, docs/COMMANDS.md).

--apply --plan: takes a SQLite backup of the Tracker DB first (backup API, into the state-backups folder), applies
exactly the plan's changes in ONE transaction (each row must still hold the plan's `before`; a row already at its
`after` is skipped, so a second run changes nothing), then re-reads and verifies every row. Run it after hours
(change freeze 08:30-15:45 IST) and only with the user's go. Logic: mia/trade_tracker/carry_repair.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mia"))

from trade_tracker import carry_repair  # noqa: E402

DATA_ROOT = ROOT / "local-data" / "docker"
DEFAULT_TRACKER_DB = DATA_ROOT / "tracker-state" / "tracker.sqlite3"
DEFAULT_FILLS_DB = DATA_ROOT / "server-state" / "news.db"
DEFAULT_OUT = DATA_ROOT / "state-backups"


def _summary(plan: dict) -> list[str]:
    lines = []
    for p in plan["pairs"]:
        if p["ok"]:
            lines.append(f"PAIR {p['position_key']} keep {p['keep']} supersede {','.join(p['supersede'])} "
                         f"carried {p['carried_quantity']} @ {p['carry_price']} realised leg {p['leg_realised']} "
                         f"(before D {p['realised_before']}, on {p['close_day']} {p['realised_today']}) "
                         f"kite: {'; '.join(c['evidence'] + (' OK' if c['ok'] else ' MISMATCH') for c in p['kite_checks'])}")
        else:
            lines.append(f"REFUSED {p['position_key']} keep {p['keep']}: {p['reason']}")
    lines.append(f"already one record: {len(plan['already_repaired'])}; records to change: {len(plan['changes'])}")
    lines.append(f"checksum {plan['checksum']}")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tracker-db", default=DEFAULT_TRACKER_DB)
    ap.add_argument("--fills-db", default=DEFAULT_FILLS_DB, help="Server DB holding broker_fills (read-only)")
    ap.add_argument("--account", default=None, help="broker_fills account hash when more than one is stored")
    ap.add_argument("--out-dir", default=DEFAULT_OUT)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--plan", default=None, help="plan JSON written by the dry run (required with --apply)")
    args = ap.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = Path(args.out_dir)

    if not args.apply:
        tracker, fills_db = carry_repair.connect_ro(args.tracker_db), carry_repair.connect_ro(args.fills_db)
        try:
            records = carry_repair.load_records(tracker)
            fills = carry_repair.load_fills(fills_db, args.account)
            created = datetime.now(timezone.utc).isoformat()
            plan = carry_repair.build_plan(records, fills, created)
        finally:
            tracker.close()
            fills_db.close()
        print("\n".join(carry_repair.table(plan)))
        print("\n".join(_summary(plan)))
        path = out / f"t407-carried-legs-plan-{stamp}.json"
        carry_repair.write_private(path, json.dumps(plan, indent=1, sort_keys=True))
        print(f"DRY RUN: nothing changed. Plan written to {path}")
        return 0

    if not args.plan:
        ap.error("--apply needs --plan <file> from a dry run")
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    if plan.get("version") != carry_repair.PLAN_VERSION:
        raise SystemExit(f"plan version {plan.get('version')} is not {carry_repair.PLAN_VERSION}")
    return carry_repair.apply_with_backup(args.tracker_db, plan, out, stamp, datetime.now(timezone.utc).isoformat())


if __name__ == "__main__":
    sys.exit(main())
