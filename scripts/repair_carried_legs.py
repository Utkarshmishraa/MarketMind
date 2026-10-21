#!/usr/bin/env python3
"""T-407 / T-405: audited repair of carried personal legs in the Tracker DB (one record per carried leg).

DRY RUN by default: reads the Tracker DB and the server's captured broker fills READ-ONLY (sqlite `mode=ro`), prints a
before/after table per record and the plan checksum, and writes the JSON plan under the state-backups folder. Nothing
in either database is changed.

    sudo /opt/mia/.venv/bin/python scripts/repair_carried_legs.py
    sudo /opt/mia/.venv/bin/python scripts/repair_carried_legs.py --apply --plan <plan.json>

--apply --plan: takes a SQLite backup of the Tracker DB first (backup API, into the state-backups folder), applies
exactly the plan's changes in ONE transaction (each row must still hold the plan's `before`; a row already at its
`after` is skipped, so a second run changes nothing), then re-reads and verifies every row. Run it after hours
(change freeze 08:30-15:45 IST) and only with the user's go. Logic: mia/trade_tracker/carry_repair.py.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT / "mia", Path("/opt/mia")):
    if (candidate / "trade_tracker" / "carry_repair.py").exists():
        sys.path.insert(0, str(candidate))
        break

from trade_tracker import carry_repair  # noqa: E402
from trade_tracker.storage import TradeRepository  # noqa: E402

DEFAULT_TRACKER_DB = "/opt/mia/trade_tracker/data/tracker.sqlite3"
DEFAULT_FILLS_DB = "/opt/mia/server/data/news.db"
DEFAULT_OUT = "/var/lib/marketmind/state-backups"


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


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
            plan = carry_repair.build_plan(carry_repair.load_records(tracker),
                                           carry_repair.load_fills(fills_db, args.account),
                                           datetime.now(timezone.utc).isoformat())
        finally:
            tracker.close()
            fills_db.close()
        print("\n".join(carry_repair.table(plan)))
        print("\n".join(_summary(plan)))
        path = out / f"t407-carried-legs-plan-{stamp}.json"
        _write_private(path, json.dumps(plan, indent=1, sort_keys=True))
        print(f"DRY RUN: nothing changed. Plan written to {path}")
        return 0

    if not args.plan:
        ap.error("--apply needs --plan <file> from a dry run")
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    if plan.get("version") != carry_repair.PLAN_VERSION:
        raise SystemExit(f"plan version {plan.get('version')} is not {carry_repair.PLAN_VERSION}")
    if carry_repair.checksum(plan["changes"]) != plan.get("checksum"):
        raise SystemExit("plan checksum mismatch: the plan file was changed")
    repo = TradeRepository(Path(args.tracker_db))
    backup = out / f"tracker-before-t407-{stamp}.sqlite3"
    out.mkdir(parents=True, exist_ok=True)
    with repo.connect() as src:   # WAL + busy_timeout (project helper)
        dst = sqlite3.connect(backup)
        try:
            src.backup(dst)
        finally:
            dst.close()
    os.chmod(backup, 0o600)
    check = sqlite3.connect(backup)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit(f"backup {backup} failed its integrity check; nothing applied")
    finally:
        check.close()
    print(f"backup {backup}")
    with repo.connect() as conn:
        conn.isolation_level = None   # explicit BEGIN IMMEDIATE / COMMIT in apply_plan
        result = carry_repair.apply_plan(conn, plan, datetime.now(timezone.utc).isoformat())
        bad = carry_repair.verify(conn, plan)
    print(f"applied {len(result['applied'])}, already applied {len(result['skipped'])}, checksum {plan['checksum']}")
    if bad:
        print(f"VERIFY FAILED for {bad}; restore from {backup}")
        return 1
    print("verified: every planned record holds its planned value")
    return 0


if __name__ == "__main__":
    sys.exit(main())
