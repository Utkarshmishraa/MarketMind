"""T-2980: the two one-off repairs of stored Tracker records left by bugs fixed on 5 Nov 2026. Dry run by default.

1. NIFTY 24500 CE, session 4 Nov (T-2810): the record was stored ``carried`` although it was opened again that session
   after the carried quantity went flat. Since T-2810 the Tracker corrects such a record itself at a later read
   (PersonalTracker._correct_false_carry); this repair applies that very rule to every stored record, so a record the
   Tracker has not reached is corrected the same way and an already corrected one is reported as such. Nothing is
   guessed: the rule needs the record's own fills read (leg number above 1, fills basis, session realised of its own
   session).
2. NIFTY 23450 CE, session 4 Nov (T-2793): the trailing stop stored as 594.30 where the one trailing rule gives 593.35.
   Every stop field of that record's payload holding exactly 594.30 becomes 593.35 (each changed path is listed). The
   record's events (personal_events: TRAIL_MOVED, TRAILING_STOP_HIT) are the history of what the Tracker did at the
   time and are NOT rewritten; the plan lists them.

Run INSIDE the trades container against its own volume (never against a copy of live data on the dev PC):

    python -m trades.repair_t2980 --db /var/lib/core/tracker/tracker.sqlite3 --out /var/lib/core/tracker/repairs
    python -m trades.repair_t2980 --db <same> --out <same> --apply --plan <the plan file the dry run wrote>

The dry run reads the database read-only and writes one plan (owner-only file) with a before/after per record and a
checksum. --apply takes a VACUUM INTO backup, applies exactly that plan in one transaction (a record changed since the
plan aborts with no change) and re-reads every row (trades.carry_repair.apply_with_backup).
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from trades import carry_repair

PLAN_VERSION = "T-2980/1"
STOP_SYMBOL, STOP_SESSION = "23450CE", "2026-11-04"
STOP_WRONG, STOP_RIGHT = 594.3, 593.35


def carry_change(pos: dict, now: datetime) -> dict | None:
    """The T-2810 correction of one stored record, or None when the rule does not change it."""
    from trades.personal_trades import PersonalTracker

    after = copy.deepcopy({k: v for k, v in pos.items() if not k.startswith("_")})
    if not PersonalTracker._correct_false_carry(after, now):
        return None
    return after


def _stop_paths(node, path: str = "") -> list[str]:
    """Every path in ``node`` whose key names a stop and whose value is exactly STOP_WRONG."""
    out = []
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else str(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and "stop" in str(key).lower() \
                    and abs(float(value) - STOP_WRONG) < 1e-9:
                out.append(here)
            else:
                out += _stop_paths(value, here)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            out += _stop_paths(value, f"{path}[{i}]")
    return out


def _set(node, path: str, value) -> None:
    parts = path.replace("[", ".[").split(".")
    for part in parts[:-1]:
        node = node[int(part[1:-1])] if part.startswith("[") else node[part]
    last = parts[-1]
    if last.startswith("["):
        node[int(last[1:-1])] = value
    else:
        node[last] = value


def stop_change(pos: dict) -> tuple[dict | None, list[str]]:
    """(payload after, changed paths) for the T-2793 record; (None, []) for any other record or nothing to change."""
    if STOP_SYMBOL not in str(pos.get("tradingsymbol") or "") or carry_repair.session_day(pos) != STOP_SESSION:
        return None, []
    after = copy.deepcopy({k: v for k, v in pos.items() if not k.startswith("_")})
    paths = _stop_paths(after)
    for path in paths:
        _set(after, path, STOP_RIGHT)
    return (after, paths) if paths else (None, [])


def build_plan(records: list[dict], events: list[dict], now: datetime) -> dict:
    changes, notes, already_corrected = [], [], []
    for pos in records:
        after, why = None, []
        fixed = carry_change(pos, now)
        if fixed is not None:
            after, why = fixed, ["T-2810 carried -> False"]
        elif pos.get("carry_corrected"):
            already_corrected.append(pos["id"])
        stopped, paths = stop_change(after or pos)
        if stopped is not None:
            after, why = stopped, why + [f"T-2793 {p}: {STOP_WRONG:.2f} -> {STOP_RIGHT:.2f}" for p in paths]
        if after is None:
            continue
        before = pos["_raw"]
        changes.append({"id": pos["id"], "role": "T-2980", "why": why, "before": before,
                        "after": carry_repair.dump(after), "status_before": pos["_row_status"],
                        "status_after": pos["_row_status"], "closed_at_after": pos.get("closed_at")})
    stop_ids = {p["id"] for p in records if STOP_SYMBOL in str(p.get("tradingsymbol") or "")
                and carry_repair.session_day(p) == STOP_SESSION}
    for ev in events:
        if ev["position_id"] in stop_ids and _stop_paths(ev["payload"]):
            notes.append(f"event {ev['event_id']} {ev['type']} {ev['at']} holds {STOP_WRONG:.2f}: history, not rewritten")
    body = {"version": PLAN_VERSION, "created_at": now.isoformat(), "changes": changes,
            "already_corrected_by_tracker": already_corrected, "notes": notes}
    body["checksum"] = carry_repair.checksum(changes)
    return body


def load_events(conn) -> list[dict]:
    rows = conn.execute("SELECT event_id, position_id, type, at, payload FROM personal_events").fetchall()
    return [{"event_id": r["event_id"], "position_id": r["position_id"], "type": r["type"], "at": r["at"],
             "payload": json.loads(r["payload"])} for r in rows]


def report(plan: dict) -> list[str]:
    lines = [f"{PLAN_VERSION}: {len(plan['changes'])} record(s) to change, checksum {plan['checksum']}"]
    for c in plan["changes"]:
        before, after = json.loads(c["before"]), json.loads(c["after"])
        lines.append(f"  {c['id']} {before.get('tradingsymbol')} session {carry_repair.session_day(before)}: "
                     + "; ".join(c["why"]) + f" (carried {before.get('carried')} -> {after.get('carried')})")
    lines += [f"  already corrected by the Tracker: {i}" for i in plan["already_corrected_by_tracker"]]
    lines += [f"  {n}" for n in plan["notes"]]
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m trades.repair_t2980", description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", required=True, help="the Tracker database (inside the trades container)")
    ap.add_argument("--out", required=True, help="folder for the plan and, with --apply, the backup")
    ap.add_argument("--apply", action="store_true", help="apply --plan (a backup is taken first)")
    ap.add_argument("--plan", help="the plan file a dry run wrote (with --apply); 'latest' = the newest one in --out")
    args = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    if args.apply:
        if not args.plan:
            ap.error("--apply needs --plan")
        import shared.session
        why = shared.session.live_data_write_refusal(now, "repair_t2980 --apply")
        if why:
            raise SystemExit(why)
        plan_path = Path(args.plan)
        if args.plan == "latest":
            plans = sorted(Path(args.out).glob("t2980-plan-*.json"))   # names carry a sortable UTC stamp
            if not plans:
                raise SystemExit(f"refused: no t2980-plan-*.json in {args.out}: run the dry run first")
            plan_path = plans[-1]
            print(f"plan {plan_path}")
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        if plan.get("version") != PLAN_VERSION:
            raise SystemExit(f"not a {PLAN_VERSION} plan")
        return carry_repair.apply_with_backup(args.db, plan, args.out, stamp, now.isoformat())
    conn = carry_repair.connect_ro(args.db)
    try:
        plan = build_plan(carry_repair.load_records(conn), load_events(conn), now)
    finally:
        conn.close()
    path = Path(args.out) / f"t2980-plan-{stamp}.json"
    carry_repair.write_private(path, json.dumps(plan, indent=1, sort_keys=True))
    print("\n".join(report(plan)))
    print(f"DRY RUN: nothing changed; plan {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
