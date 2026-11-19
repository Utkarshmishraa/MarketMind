"""T-4223: a poll-based close stored beside its own fills leg (live 19 Nov 2026, Account B, NIFTY 25250 Call and HYUNDAI
2160 Call). Dry run by default.

What was wrong: with the lead account's trade journal unread, the tracker closed each leg from the positions read alone
(a poll-based record: ``UNKNOWN_NO_FILLS``, exit = last polled price, no fills, so no net). The old build's book-day rule
(T-4013) had stored it with the NEXT session's date, so the pass that later read the fills did not reconcile it with its
leg and stored the leg a second time from the fills. The closed list showed one close twice: "Net not known" and the leg
with its net. The tracker now reconciles such a record (trades.personal_legs ``_dated_after_its_close``); this repair
retires the copies that were already stored.

A copy is a CLOSED, not carried record on the fills-less basis with no leg number that (1) lies inside exactly one CLOSED
fills record of the same contract and side (first seen from a minute before the leg's first fill to its last fill, closed
from its first fill to two minutes after its last) and (2) holds no more than that leg's quantity. It is marked
SUPERSEDED with a pointer to that record and every previous value in ``repair_history`` (never deleted, never counted:
the T-407 way, trades.carry_repair). A copy with no single such record is listed with the reason and left alone: nothing
is guessed, and a poll-based close with no fills leg of its own stays the honest "not known".

Run INSIDE the trades container against its own volume (never against a copy of live data on the dev PC):

    python -m trades.repair_poll_copies                    # dry run: writes the plan, prints before / after
    python -m trades.repair_poll_copies --apply --plan latest

--apply is refused while the change freeze holds (shared.session.live_data_write_refusal), takes a VACUUM INTO backup,
applies exactly the plan in one transaction (a record changed since the plan aborts with no change; a record that
already holds the plan's value is skipped, so a second run changes nothing) and re-reads every row
(trades.carry_repair.apply_with_backup).
"""
from __future__ import annotations

import copy
import sys
from datetime import datetime, timedelta

from shared.contracts.numeric import parse_number
from trades import carry_repair, fills_basis

PLAN_VERSION = "T-4223-poll-copies/1"
PLAN_PREFIX = "t4223-poll-copies-plan"
OPEN_SLACK = timedelta(seconds=60)    # a poll-based record is first seen at or after its first fill
CLOSE_SLACK = timedelta(seconds=120)  # and sees the flat position at or a little after the last one


def _is_poll_close(pos: dict) -> bool:
    return (pos.get("_row_status") == "CLOSED" and pos.get("closed_at") and pos.get("pnl_basis") == "UNKNOWN_NO_FILLS"
            and not pos.get("leg_no") and not pos.get("carried") and not pos.get("carried_into"))


def _is_fills_leg(pos: dict) -> bool:
    return (pos.get("_row_status") == "CLOSED" and pos.get("closed_at") and pos.get("pnl_basis") == fills_basis.BASIS
            and pos.get("leg_no") and not pos.get("carried") and pos.get("opened_at_basis") == "FIRST_FILL")


def _inside(poll: dict, leg: dict) -> bool:
    """The poll-based record's life (first seen .. closed) lies inside the leg's (first fill .. last fill)."""
    seen = carry_repair._parse(poll.get("opened_at") or poll.get("first_seen"))
    closed = carry_repair._parse(poll.get("closed_at"))
    first, last = carry_repair._parse(leg.get("opened_at")), carry_repair._parse(leg.get("closed_at"))
    if None in (seen, closed, first, last):
        return False
    held, whole = abs(parse_number(poll.get("quantity")) or 0), abs(parse_number(leg.get("quantity")) or 0)
    return (poll.get("position_key") == leg.get("position_key") and poll.get("side") == leg.get("side")
            and first - OPEN_SLACK <= seen <= last and first <= closed <= last + CLOSE_SLACK
            and 0 < held <= whole)


def build_plan(records: list[dict], created_at: str) -> dict:
    """Every stored poll-based close that lies inside one fills record of its contract: its record and the record that
    holds the leg, or why not."""
    legs_of = [p for p in records if _is_fills_leg(p)]
    legs, changes = [], []
    for pos in (p for p in records if _is_poll_close(p)):
        own = [leg for leg in legs_of if leg is not pos and _inside(pos, leg)]
        row = {"id": pos["id"], "symbol": pos.get("tradingsymbol"), "opened_at": pos.get("opened_at"),
               "closed_at": pos.get("closed_at"), "session_date": pos.get("session_date"),
               "quantity": pos.get("quantity")}
        if len(own) != 1:
            reason = ("no closed fills record of its contract holds its life: it stays a close with no fills"
                      if not own else f"{len(own)} closed fills records hold its life: superseding it would be a guess")
            legs.append({**row, "ok": False, "reason": reason})
            continue
        after = {k: v for k, v in copy.deepcopy(pos).items() if not k.startswith("_")}
        after["status"] = carry_repair.SUPERSEDED
        after.setdefault("repair_history", []).append({
            "type": "POLL_COPY_OF_FILLS_LEG", "at": created_at, "ticket": "T-4223", "plan": PLAN_VERSION,
            "own_leg_record": own[0]["id"],
            "previous": {k: pos.get(k) for k in ("status", "closed_at", "leg_no", "realised", "exit_price", "session_date")},
            "reason": "closed from the positions read alone while its fills were not read; the leg's own record holds "
                      "the fills, the net and the charges"})
        legs.append({**row, "ok": True, "own_leg_record": own[0]["id"]})
        changes.append({"id": pos["id"], "role": "COPY", "status_before": pos["_row_status"],
                        "status_after": carry_repair.SUPERSEDED, "closed_at_after": pos.get("closed_at"),
                        "before": pos["_raw"], "after": carry_repair.dump(after)})
    return {"version": PLAN_VERSION, "created_at": created_at, "legs": legs, "changes": changes,
            "checksum": carry_repair.checksum(changes)}


def report(plan: dict) -> list[str]:
    lines = [f"{PLAN_VERSION}: {len(plan['changes'])} record(s) to supersede, checksum {plan['checksum']}"]
    for leg in plan["legs"]:
        head = (f"  {leg['id']} {leg['symbol']} first seen {leg['opened_at']}, closed {leg['closed_at']}, "
                f"quantity {leg['quantity']}, session date {leg['session_date']}")
        lines.append(head + (f": a copy of {leg['own_leg_record']}'s leg: SUPERSEDED" if leg["ok"]
                             else f": left alone: {leg['reason']}"))
    return lines


def main(argv: list[str] | None = None) -> int:
    def build(records: list[dict], now: datetime) -> tuple[dict, list[str]]:
        plan = build_plan(records, now.isoformat())
        return plan, report(plan)

    return carry_repair.run_cli(argv, prog="trades.repair_poll_copies", doc=__doc__, version=PLAN_VERSION,
                                plan_prefix=PLAN_PREFIX, what="repair_poll_copies", build=build)


if __name__ == "__main__":
    sys.exit(main())
