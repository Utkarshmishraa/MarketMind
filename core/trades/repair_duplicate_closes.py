"""T-4203: one close stored as several closed records (live 19 Nov 2026, Account B, NIFTY 25150 Call). Dry run by default.

What was wrong: after a same-day re-entry the old build's book-day rule (T-4013) renumbered the re-entry's OPEN record
leg 1, the number of the CARRIED leg the morning's sale had closed. When the re-entry closed, the record was closed with
that carried leg's entry, exit and fills (so with the carried leg's exit TIME, before the re-entry's own entry), and the
re-entry's own closed leg was backfilled as a second record. Live: four closed rows for one close (ids 9ed20798e411,
6d71d4f407c3, 6b2f8987523c, 15a57fe77239) and three leg records (8d5979ee43d4, 8eabd44b82f2, cfb5f9aac68b) that each
hold the re-entry's real figures. The three copies counted the carried leg's loss again in the day's gross, net and
charges (3 x 18,304.01 gross, 3 x 18,418.01 net, 3 x 114.00 charges), in the trade counts and in the week's "not known".
The Tracker now closes a record only as the leg its own entry fill started (personal_rules.own_leg).

This repair marks each such copy SUPERSEDED (kept with a pointer to the record that holds the real leg and every
previous value in ``repair_history``; never deleted, never counted: the T-407 way, trades.carry_repair). A copy is a
CLOSED record that (1) was entered on a fill AFTER the time it says it closed (impossible for a real leg) and (2) has the
same contract, side, quantity, entry, exit and exit time as another CLOSED record of the contract (the leg it copied),
and (3) whose own entry time is the entry time of one more CLOSED record of the same contract that is not a copy (the
re-entry's real leg). Anything else is listed with the reason and left alone; nothing is guessed.

Run INSIDE the trades container against its own volume (never against a copy of live data on the dev PC):

    python -m trades.repair_duplicate_closes                    # dry run: writes the plan, prints before / after
    python -m trades.repair_duplicate_closes --apply --plan latest

--apply is refused while the change freeze holds (shared.session.live_data_write_refusal), takes a VACUUM INTO backup,
applies exactly the plan in one transaction (a record changed since the plan aborts with no change; a record that
already holds the plan's value is skipped, so a second run changes nothing) and re-reads every row
(trades.carry_repair.apply_with_backup).
"""
from __future__ import annotations

import copy
import sys
from datetime import datetime

from shared.contracts.numeric import parse_number
from trades import carry_repair

PLAN_VERSION = "T-4203-duplicate-closes/1"
PLAN_PREFIX = "t4203-duplicate-closes-plan"


def _same_close(a: dict, b: dict) -> bool:
    """One close: the same contract and side, quantity, entry, exit and exit time (to the paise)."""
    def num(p, k):
        return parse_number(p.get(k))

    return (a.get("position_key") == b.get("position_key") and a.get("side") == b.get("side")
            and carry_repair._parse(a.get("closed_at")) == carry_repair._parse(b.get("closed_at"))
            and num(a, "quantity") == num(b, "quantity")
            and all(num(a, k) is not None and num(b, k) is not None and abs(num(a, k) - num(b, k)) <= carry_repair.TOL
                    for k in ("entry_price", "exit_price")))


def _entered_after_close(pos: dict) -> bool:
    opened, closed = carry_repair._parse(pos.get("opened_at")), carry_repair._parse(pos.get("closed_at"))
    return pos.get("opened_at_basis") == "FIRST_FILL" and opened is not None and closed is not None and opened > closed


def build_plan(records: list[dict], created_at: str) -> dict:
    """Every stored CLOSED copy of another leg's close: its record and the record that holds its own leg, or why not."""
    closed = [p for p in records if p.get("_row_status") == "CLOSED" and p.get("closed_at")]
    legs, changes = [], []
    for pos in closed:
        if not _entered_after_close(pos):
            continue
        copied = [p for p in closed if p is not pos and not _entered_after_close(p) and _same_close(p, pos)]
        own = [p for p in closed if p is not pos and not _entered_after_close(p) and not _same_close(p, pos)
               and p.get("position_key") == pos.get("position_key") and p.get("side") == pos.get("side")
               and carry_repair._parse(p.get("opened_at")) == carry_repair._parse(pos.get("opened_at"))]
        row = {"id": pos["id"], "symbol": pos.get("tradingsymbol"), "opened_at": pos.get("opened_at"),
               "closed_at": pos.get("closed_at"), "realised": pos.get("realised")}
        if len(copied) != 1:
            legs.append({**row, "ok": False, "reason": "it copies no single other closed record (found "
                                                       f"{len(copied)}): left alone"})
            continue
        if len(own) != 1:
            legs.append({**row, "ok": False, "reason": "no single closed record holds its own leg (found "
                                                       f"{len(own)}): superseding it would lose the trade"})
            continue
        after = {k: v for k, v in copy.deepcopy(pos).items() if not k.startswith("_")}
        after["status"] = carry_repair.SUPERSEDED
        after.setdefault("repair_history", []).append({
            "type": "DUPLICATE_CLOSE_OF_ANOTHER_LEG", "at": created_at, "ticket": "T-4203", "plan": PLAN_VERSION,
            "copy_of": copied[0]["id"], "own_leg_record": own[0]["id"],
            "previous": {k: pos.get(k) for k in ("status", "closed_at", "leg_no", "realised", "exit_price")},
            "reason": "closed with the carried leg's entry, exit and fills after a wrong leg number; the re-entry's "
                      "own closed leg is its own record"})
        legs.append({**row, "ok": True, "copy_of": copied[0]["id"], "own_leg_record": own[0]["id"]})
        changes.append({"id": pos["id"], "role": "COPY", "status_before": pos["_row_status"],
                        "status_after": carry_repair.SUPERSEDED, "closed_at_after": pos.get("closed_at"),
                        "before": pos["_raw"], "after": carry_repair.dump(after)})
    return {"version": PLAN_VERSION, "created_at": created_at, "legs": legs, "changes": changes,
            "checksum": carry_repair.checksum(changes)}


def report(plan: dict) -> list[str]:
    lines = [f"{PLAN_VERSION}: {len(plan['changes'])} record(s) to supersede, checksum {plan['checksum']}"]
    for leg in plan["legs"]:
        head = (f"  {leg['id']} {leg['symbol']} entered {leg['opened_at']}, closed {leg['closed_at']}, "
                f"realised {leg['realised']}")
        lines.append(head + (f": copy of {leg['copy_of']}, its own leg is {leg['own_leg_record']}: SUPERSEDED"
                             if leg["ok"] else f": left alone: {leg['reason']}"))
    done = [leg for leg in plan["legs"] if leg["ok"] and parse_number(leg["realised"]) is not None]
    if done:
        lines.append(f"  gross counted again by these copies: {round(sum(parse_number(l['realised']) for l in done), 2)}"
                     " (comes off the day's gross, net, charges and trade counts)")
    return lines


def main(argv: list[str] | None = None) -> int:
    def build(records: list[dict], now: datetime) -> tuple[dict, list[str]]:
        plan = build_plan(records, now.isoformat())
        return plan, report(plan)

    return carry_repair.run_cli(argv, prog="trades.repair_duplicate_closes", doc=__doc__, version=PLAN_VERSION,
                                plan_prefix=PLAN_PREFIX, what="repair_duplicate_closes", build=build)


if __name__ == "__main__":
    sys.exit(main())
