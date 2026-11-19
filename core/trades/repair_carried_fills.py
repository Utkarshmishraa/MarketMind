"""T-3739: a carried leg stored before the fix gets the fills and the charges of its earlier-session part exits. Dry run
by default.

What was wrong: at every carry-in the Tracker kept only the MONEY a leg had booked in earlier sessions
(``carry_in.realised_before``). The next fills read replaced the record's fill list with the lots still held and the new
session's fills, so the fills of the part exits were dropped from the record, and (before 17 Nov 2026) their orders'
charges were never counted. A closed carried leg then showed "booked earlier" money with no fills behind it and a net
that was too high by those charges (account A, 19 Nov 2026: NIFTY 24800 CE and BANKNIFTY 58000 CE, 88,557.75 in all).
The Tracker now keeps both at the carry-in (``carry_in.fills_before`` / ``charges_before``).

This repair rebuilds them for the stored legs with the SAME functions, from the server's stored broker fills of the
leg's earlier sessions (read-only GET /kite/trade-journal, through the Tracker's own ``_session_fills``): the fills
build the leg (fills_basis.build_legs), which must still be OPEN on the record's side with Kite's carried quantity,
entered in the record's session, and book exactly the stored ``realised_before``; then its booked part is kept
(fills_basis.fills_before_of) and charged (fills_basis.booked_part_charges), one read for both
(PersonalTracker._realised_from_store, the Tracker's own carry-in repair). Nothing is guessed: a leg that fails
a check is listed with the reason and left alone. Only ``carry_in`` (fills_before, charges_before, their reasons and
bases) and an audit row in ``repair_history`` change; ``realised_before`` and every other figure of the record stay.
The dry run prints each leg before / after: its charges and net (the Trades view's own contract,
PersonalTracker._contract) and how many fills it lists and what they add up to against its gross.

Run INSIDE the trades container against its own volume (never against a copy of live data on the dev PC):

    python -m trades.repair_carried_fills                    # dry run: writes the plan, prints before / after
    python -m trades.repair_carried_fills --apply --plan latest

--apply is refused while the change freeze holds (shared.session.live_data_write_refusal), takes a VACUUM INTO backup,
applies exactly the plan in one transaction (a record changed since the plan aborts with no change; a record that
already holds the plan's value is skipped, so a second run changes nothing) and re-reads every row
(trades.carry_repair.apply_with_backup).
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import shared.session
from shared.contracts.numeric import parse_number
from trades import carry_repair, fills_basis

PLAN_VERSION = "T-3739-carried-fills/2"
PLAN_GLOB = "t3739-carried-fills-plan-*.json"
BASIS = "STORED_SESSION_FILLS booked part (T-3739 repair)"
FIGURES = ("charges_before", "charges_since_entry", "net_since_entry", "charges_since_entry_scope",
           "gross_since_entry")


def missing(pos: dict) -> tuple[bool, bool]:
    """(charges of the earlier part exits not recorded, their fills not kept) for a stored OPEN or CLOSED leg whose
    carry-in booked money earlier; (False, False) for every other record."""
    carry = pos.get("carry_in") or None
    if pos.get("_row_status", pos.get("status")) not in ("OPEN", "CLOSED") or not carry:
        return False, False
    if parse_number(carry.get("realised_before")) is None:
        return False, False   # the money itself is unknown: the Tracker's own carry-in repair (T-2168) owns that
    return fills_basis.charges_before_of(carry)[0] is None, fills_basis.earlier_fills(carry)[1] is not None


def figures(pos: dict) -> dict:
    """The leg's charges and net as the Trades view computes them (THE per-leg contract), and its listed fills: how
    many, and what they add up to (sales less buys), which for a closed leg with every fill listed is its gross."""
    from trades.personal_trades import PersonalTracker

    clean = {k: v for k, v in pos.items() if not k.startswith("_")}
    c = PersonalTracker._contract(clean, PersonalTracker._costs_cfg(), True)
    rows = PersonalTracker._fills_view(clean).get("fills") or []
    total = round(sum((1 if r["side"] == "SELL" else -1) * int(r["qty"]) * float(r["price"]) for r in rows), 2)
    return {**{k: c.get(k) for k in FIGURES}, "fills_listed": len(rows), "fills_add_up_to": total}


async def _leg_store(tracker, client, pos: dict) -> dict:
    """{charges_before, fills_before, sessions} from the server's stored fills, or {reason}. The Tracker's own read of
    a carried leg's earlier sessions (``_realised_from_store``: the fills must build the leg OPEN on the record's side
    with the carried quantity, entered in the record's session at or before it was first seen); here the money they
    book must also be exactly the money the record holds."""
    carry = pos["carry_in"]
    if not carry.get("day") or not parse_number(carry.get("overnight_quantity")):
        return {"reason": "the carry-in names no day or no carried quantity"}
    found = await tracker._realised_from_store(client, pos["position_key"], pos, carry, carry["day"])
    if found is None:
        return {"reason": "the server's stored fills could not be read"}
    if found.get("realised_before") is None:
        return {"reason": found["reason"]}
    if abs(float(found["realised_before"]) - float(parse_number(carry.get("realised_before")) or 0.0)) > carry_repair.TOL:
        return {"reason": f"the stored fills book {round(found['realised_before'], 2)} before the carry, the record "
                          f"{carry.get('realised_before')}"}
    rows = found["fills_before"]
    booked = sum((1 if r["side"] == "SELL" else -1) * int(r["qty"]) * float(r["price"]) for r in rows)
    if abs(booked - float(found["realised_before"])) > carry_repair.TOL             or sum((1 if r["side"] == "BUY" else -1) * int(r["qty"]) for r in rows) != 0:
        return {"reason": "the booked part of the stored fills does not add up to the money booked before the carry"}
    ch = found["charges_before"]
    if ch["total"] is None:
        return {"reason": ch["reason"] or "charges unknown"}
    return {"charges_before": ch["total"], "fills_before": rows, "sessions": found["sessions"]}


async def _plan(records: list[dict], tracker, created_at: str) -> dict:
    legs, changes = [], []
    async with tracker._client() as client:
        for pos in records:
            no_charges, no_fills = missing(pos)
            if not (no_charges or no_fills):
                continue
            found = await _leg_store(tracker, client, pos)
            row = {"id": pos["id"], "symbol": pos.get("tradingsymbol"), "status": pos.get("_row_status"),
                   "before": figures(pos)}
            if found.get("reason"):
                legs.append({**row, "ok": False, "reason": found["reason"]})
                continue
            after = {k: v for k, v in copy.deepcopy(pos).items() if not k.startswith("_")}
            carry, audit = after["carry_in"], {"type": "CARRY_IN_PART_EXITS", "at": created_at, "ticket": "T-3739",
                                               "plan": PLAN_VERSION, "sessions": found["sessions"], "basis": BASIS,
                                               "previous": {}}
            if no_charges:   # charges the fixed carry-in already kept are never replaced
                carry.update(charges_before=found["charges_before"], charges_before_reason=None,
                             charges_before_basis=BASIS)
                audit["charges_before"] = found["charges_before"]
                audit["previous"]["charges_before"] = None
            if no_fills:
                audit["previous"]["fills_before"] = carry.get("fills_before")
                carry.update(fills_before=found["fills_before"], fills_before_reason=None, fills_before_basis=BASIS)
                audit["fills_before"] = len(found["fills_before"])
            after.setdefault("repair_history", []).append(audit)
            assert missing(after) == (False, False)
            legs.append({**row, "ok": True, "after": figures(after)})
            changes.append({"id": pos["id"], "role": "PART_EXITS", "status_before": pos["_row_status"],
                            "status_after": pos["_row_status"], "closed_at_after": pos.get("closed_at"),
                            "before": pos["_raw"], "after": carry_repair.dump(after)})
    return {"version": PLAN_VERSION, "created_at": created_at, "legs": legs, "changes": changes,
            "checksum": carry_repair.checksum(changes)}


def build_plan(records: list[dict], tracker, created_at: str) -> dict:
    """Every stored leg needing the repair: its kept fills and charges with before / after figures, or why not."""
    return asyncio.run(_plan(records, tracker, created_at))


def _line(tag: str, f: dict) -> str:
    return (f"{tag} charges_before {f['charges_before']}, charges {f['charges_since_entry']}, "
            f"net {f['net_since_entry']}, scope {f['charges_since_entry_scope']}; {f['fills_listed']} fill(s) listed "
            f"adding up to {f['fills_add_up_to']} of gross {f['gross_since_entry']}")


def report(plan: dict) -> list[str]:
    lines = [f"{PLAN_VERSION}: {len(plan['changes'])} leg(s) to change, checksum {plan['checksum']}"]
    for leg in plan["legs"]:
        lines.append(f"  {leg['id']} {leg['symbol']} ({leg['status']}) " + _line("before:", leg["before"]))
        pad = " " * len(leg["id"])
        lines.append(f"  {pad} " + _line("after: ", leg["after"]) if leg["ok"]
                     else f"  {pad} left alone: {leg['reason']}")
    done = [leg for leg in plan["legs"] if leg["ok"] and leg["status"] == "CLOSED"]
    nets = [(leg["before"]["net_since_entry"], leg["after"]["net_since_entry"]) for leg in done]
    if nets and all(b is not None and a is not None for b, a in nets):
        lines.append(f"  closed legs' net after charges: {round(sum(b for b, _ in nets), 2)} before, "
                     f"{round(sum(a for _, a in nets), 2)} after (the earlier sales' charges come off)")
    return lines


def main(argv: list[str] | None = None, tracker=None) -> int:
    """``tracker``: the PersonalTracker whose stored-fills read is used (tests pass one with a mocked server); default
    one built from the container's environment (SERVER_API_BASE_URL)."""
    db = os.getenv("TRACKER_DB_PATH") or "/var/lib/mia/tracker/tracker.sqlite3"
    ap = argparse.ArgumentParser(prog="python -m trades.repair_carried_fills", description=__doc__.split("\n\n")[0])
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
        why = shared.session.live_data_write_refusal(now, "repair_carried_fills --apply")
        if why:
            raise SystemExit(why)
        plan_path = Path(args.plan)
        if args.plan == "latest":
            plans = sorted(out.glob(PLAN_GLOB))   # names carry a sortable UTC stamp
            if not plans:
                raise SystemExit(f"refused: no {PLAN_GLOB} in {out}: run the dry run first")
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
    path = out / f"t3739-carried-fills-plan-{stamp}.json"
    carry_repair.write_private(path, json.dumps(plan, indent=1, sort_keys=True))
    print("\n".join(report(plan)))
    print(f"DRY RUN: nothing changed; plan {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
