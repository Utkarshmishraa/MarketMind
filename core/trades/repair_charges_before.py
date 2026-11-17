"""T-3739 follow-up: a leg carried in before 17 Nov 2026 gets the charges of its earlier-session part exits. Dry run by
default.

Since T-3739 the Tracker keeps, at every carry-in, the charges of the part exits a carried leg booked in earlier
sessions (``carry_in.charges_before``) and the closed net takes them off. A carry-in recorded before that has
``realised_before`` (money booked earlier) but no ``charges_before``: its net leaves those charges out and its
``charges_since_entry_scope`` says WITHOUT_EARLIER_SESSION_SALES (fills_basis.charges_before_of).

This repair recomputes ``charges_before`` for those stored legs with the SAME functions the fix added, from the server's
stored broker fills of the leg's earlier sessions (read-only GET /kite/trade-journal, through the Tracker's own
``_session_fills``): the fills build the leg (fills_basis.build_legs), which must still be OPEN on the record's side with
Kite's carried quantity, entered in the record's session, and book exactly the stored ``realised_before``; then
fills_basis.booked_part_charges gives the charges. Nothing is guessed: a leg that fails a check is listed with the
reason and left alone. Only ``carry_in`` (charges_before, its reason and basis) and an audit row in ``repair_history``
change; the before / after net of each leg is printed (the Trades view's own contract, PersonalTracker._contract).

Run INSIDE the trades container against its own volume (never against a copy of live data on the dev PC):

    python -m trades.repair_charges_before                    # dry run: writes the plan, prints before / after
    python -m trades.repair_charges_before --apply --plan latest

--apply is refused while the change freeze holds (shared.session.live_data_write_refusal), takes a VACUUM INTO backup,
applies exactly the plan in one transaction (a record changed since the plan aborts with no change) and re-reads every
row (trades.carry_repair.apply_with_backup).
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import shared.session
from shared.contracts.numeric import parse_number
from trades import carry_repair, fills_basis
from trades.personal_config import session_day, tracker_schedule
from trades.personal_rules import _parse

PLAN_VERSION = "T-3739-charges-before/1"
BASIS = "STORED_SESSION_FILLS booked_part_charges (T-3739 repair)"
FIGURES = ("charges_before", "charges_since_entry", "net_since_entry", "charges_since_entry_scope")


def needs_repair(pos: dict) -> bool:
    """A stored OPEN or CLOSED leg whose carry-in booked money earlier but kept no charges for it."""
    carry = pos.get("carry_in") or None
    if pos.get("_row_status", pos.get("status")) not in ("OPEN", "CLOSED") or not carry:
        return False
    return fills_basis.charges_before_of(carry) == (None, fills_basis.CHARGES_BEFORE_NOT_RECORDED)


def figures(pos: dict) -> dict:
    """The leg's charges and net as the Trades view computes them (THE per-leg contract)."""
    from trades.personal_trades import PersonalTracker

    clean = {k: v for k, v in pos.items() if not k.startswith("_")}
    c = PersonalTracker._contract(clean, PersonalTracker._costs_cfg(), True)
    return {k: c.get(k) for k in FIGURES}


async def _leg_charges(tracker, client, pos: dict) -> dict:
    """{charges_before, sessions} or {charges_before: None, reason}."""
    carry = pos["carry_in"]
    key, today = pos["position_key"], carry.get("day")
    first = carry.get("from_session") or carry_repair.session_day(pos)
    overnight = abs(int(parse_number(carry.get("overnight_quantity")) or 0))
    if not today or not overnight:
        return {"charges_before": None, "reason": "the carry-in names no day or no carried quantity"}
    sched = tracker_schedule(tracker.cfg)
    if sched is None:
        return {"charges_before": None, "reason": "no trading calendar to list the sessions the leg was held"}
    sessions, day = [], date.fromisoformat(first)
    while day.isoformat() < today:
        if len(sessions) >= tracker.CARRY_REPAIR_MAX_SESSIONS:
            return {"charges_before": None,
                    "reason": f"the leg was held more than {tracker.CARRY_REPAIR_MAX_SESSIONS} sessions"}
        sessions.append(day.isoformat())
        day = shared.session.next_session(day, schedule=sched)
    fills: list[dict] = []
    for session in sessions:
        parsed = await tracker._session_fills(client, session, today, pos.get("account_id"))
        if parsed is None:
            return {"charges_before": None, "reason": f"the server's stored fills of {session} could not be read"}
        if any(f is None for f in parsed):
            return {"charges_before": None, "reason": f"a stored fill of {session} is unusable"}
        fills += [f for f in parsed if fills_basis.contract_key(f) == key]
    legs = fills_basis.build_legs(fills).get(key) or []
    leg = legs[-1] if legs else None
    entry = _parse(leg.get("entry_at")) if leg else None
    if leg is None or leg["status"] != "OPEN" or leg["side"] != pos.get("side") or leg["open_quantity"] != overnight \
            or entry is None or session_day(entry, tracker.cfg) != first or not leg.get("realised_known"):
        return {"charges_before": None, "reason": "the stored fills do not match this leg (side, carried quantity or "
                                                  "entry)"}
    if abs(float(leg["realised"]) - float(parse_number(carry.get("realised_before")) or 0.0)) > carry_repair.TOL:
        return {"charges_before": None, "reason": f"the stored fills book {round(leg['realised'], 2)} before the carry, "
                                                  f"the record {carry.get('realised_before')}"}
    ch = fills_basis.booked_part_charges({**pos, "fill_list": leg["fill_list"]}, overnight, tracker._costs_cfg())
    if ch["total"] is None:
        return {"charges_before": None, "reason": ch["reason"] or "charges unknown"}
    return {"charges_before": ch["total"], "sessions": sessions}


async def _plan(records: list[dict], tracker, created_at: str) -> dict:
    legs, changes = [], []
    async with tracker._client() as client:
        for pos in records:
            if not needs_repair(pos):
                continue
            found = await _leg_charges(tracker, client, pos)
            row = {"id": pos["id"], "symbol": pos.get("tradingsymbol"), "status": pos.get("_row_status"),
                   "before": figures(pos)}
            if found["charges_before"] is None:
                legs.append({**row, "ok": False, "reason": found["reason"]})
                continue
            after = {k: v for k, v in copy.deepcopy(pos).items() if not k.startswith("_")}
            after["carry_in"].update(charges_before=found["charges_before"], charges_before_reason=None,
                                     charges_before_basis=BASIS)
            after.setdefault("repair_history", []).append({
                "type": "CARRY_IN_CHARGES_BEFORE", "at": created_at, "ticket": "T-3739", "plan": PLAN_VERSION,
                "sessions": found["sessions"], "basis": BASIS, "charges_before": found["charges_before"],
                "previous": {"charges_before": None, "reason": fills_basis.CHARGES_BEFORE_NOT_RECORDED}})
            assert fills_basis.charges_before_of(after["carry_in"]) == (found["charges_before"], None)
            legs.append({**row, "ok": True, "after": figures(after)})
            changes.append({"id": pos["id"], "role": "CHARGES_BEFORE", "status_before": pos["_row_status"],
                            "status_after": pos["_row_status"], "closed_at_after": pos.get("closed_at"),
                            "before": pos["_raw"], "after": carry_repair.dump(after)})
    return {"version": PLAN_VERSION, "created_at": created_at, "legs": legs, "changes": changes,
            "checksum": carry_repair.checksum(changes)}


def build_plan(records: list[dict], tracker, created_at: str) -> dict:
    """Every stored leg needing the repair: its new charges_before and before / after figures, or why not."""
    return asyncio.run(_plan(records, tracker, created_at))


def report(plan: dict) -> list[str]:
    lines = [f"{PLAN_VERSION}: {len(plan['changes'])} leg(s) to change, checksum {plan['checksum']}"]
    for leg in plan["legs"]:
        b = leg["before"]
        lines.append(f"  {leg['id']} {leg['symbol']} ({leg['status']}) before: charges_before {b['charges_before']}, "
                     f"charges {b['charges_since_entry']}, net {b['net_since_entry']}, "
                     f"scope {b['charges_since_entry_scope']}")
        if leg["ok"]:
            a = leg["after"]
            lines.append(f"  {' ' * len(leg['id'])} after:  charges_before {a['charges_before']}, "
                         f"charges {a['charges_since_entry']}, net {a['net_since_entry']}, "
                         f"scope {a['charges_since_entry_scope']}")
        else:
            lines.append(f"  {' ' * len(leg['id'])} left alone: {leg['reason']}")
    return lines


def main(argv: list[str] | None = None, tracker=None) -> int:
    """``tracker``: the PersonalTracker whose stored-fills read is used (tests pass one with a mocked server); default
    one built from the container's environment (SERVER_API_BASE_URL)."""
    db = os.getenv("TRACKER_DB_PATH") or "/var/lib/mia/tracker/tracker.sqlite3"
    ap = argparse.ArgumentParser(prog="python -m trades.repair_charges_before", description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", default=db, help="the Tracker database (inside the trades container)")
    ap.add_argument("--out", default=None, help="folder for the plan and the backup (default: <db folder>/repairs)")
    ap.add_argument("--apply", action="store_true", help="apply --plan (a backup is taken first)")
    ap.add_argument("--plan", help="the plan file a dry run wrote (with --apply); 'latest' = the newest one in --out")
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else Path(args.db).parent / "repairs"
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
    if args.apply:
        if not args.plan:
            ap.error("--apply needs --plan")
        why = shared.session.live_data_write_refusal(now, "repair_charges_before --apply")
        if why:
            raise SystemExit(why)
        plan_path = Path(args.plan)
        if args.plan == "latest":
            plans = sorted(out.glob("t3739-charges-before-plan-*.json"))   # names carry a sortable UTC stamp
            if not plans:
                raise SystemExit(f"refused: no t3739-charges-before-plan-*.json in {out}: run the dry run first")
            plan_path = plans[-1]
            print(f"plan {plan_path}")
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        if plan.get("version") != PLAN_VERSION:
            raise SystemExit(f"not a {PLAN_VERSION} plan")
        return carry_repair.apply_with_backup(args.db, plan, out, stamp, now.isoformat())
    if tracker is None:
        from trades.personal_trades import PersonalTracker
        tracker = PersonalTracker(None)
    conn = carry_repair.connect_ro(args.db)
    try:
        records = carry_repair.load_records(conn)
    finally:
        conn.close()
    plan = build_plan(records, tracker, now.isoformat())
    path = out / f"t3739-charges-before-plan-{stamp}.json"
    carry_repair.write_private(path, json.dumps(plan, indent=1, sort_keys=True))
    print("\n".join(report(plan)))
    print(f"DRY RUN: nothing changed; plan {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
