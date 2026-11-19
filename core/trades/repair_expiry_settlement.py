"""T-4015 / T-3930: an index option that expired with no exit fill and was stored "Net not known" is booked at its
settlement. Dry run by default.

What was wrong: a leg held into its expiry has no exit fill. When Kite stopped listing it (the next morning) the Tracker
closed it at its last polled price, dated that morning, with an unknown P&L; the index's close of the expiry day (the
final settlement price while the exchange's basis is the index close, config/derivatives_settlement.yaml) was never
read, so its settlement stayed unknown too (live: SENSEX 12 Nov 82600 CE, NIFTY 17 Nov 25000 CE and 25350 CE, NIFTY
3 Nov 23600 CE). The Tracker now reads the official close after the expiry day's close and books such a leg at its
settlement when it closes it (PersonalTracker._settle_expired).

This repair does the same for the stored legs, with the SAME functions: the index's official close of the expiry day
from market-data's recorded day bar (trades.day_range.official_close: no Kite call, only once shared.session says the
close is known), the settlement record (trades.expiry_settlement.settlement_record: exercised in the money at its
intrinsic value, exercise STT on a bought option at the dated rate; worthless out of the money) and the booked fields
(expiry_settlement.settled_fields): closed at the end of the contract's trading on its expiry day, exit = the
settlement price, realised = (settlement - average entry) x quantity plus what its part exits booked that day. A stored
leg kept no fills, so its entry charges are an ESTIMATE (the entry as one order at the average price), labelled so on
the record and on the page. Nothing is guessed: a leg whose close, settlement rule or part exits are not known is
listed with the reason and left alone. Only the booked fields, ``expiry_close`` and an audit row in ``repair_history``
(with every previous value) change.

Run INSIDE the trades container against its own volume (never against a copy of live data on the dev PC):

    python -m trades.repair_expiry_settlement                    # dry run: writes the plan, prints before / after
    python -m trades.repair_expiry_settlement --apply --plan latest

--apply is refused while the change freeze holds, takes a backup, applies exactly the plan in one transaction (a
record changed since the plan aborts with no change; one that already holds the plan's value is skipped, so a second
run changes nothing) and re-reads every row (trades.carry_repair.run_cli).
"""
from __future__ import annotations

import copy
import sys
from datetime import date, datetime

import httpx

from shared.contracts.kite_names import index_root
from trades import carry_repair, day_range, expiry_settlement
from trades.personal_config import NOT_IN_ACCOUNT, close_kind_of, contract_expired, tracker_schedule

PLAN_VERSION = "T-4015-expiry-settlement/1"
PLAN_PREFIX = "t4015-expiry-settlement-plan"
KEPT = ("status", "closed_at", "exit_price", "exit_price_basis", "close_kind", "realised", "unrealised", "pnl",
        "leg_pnl", "closed_quantity", "pnl_basis", "entry_price", "order_values", "buy_value", "sell_value",
        "order_values_basis", "expiry_close")


def needs_repair(pos: dict) -> bool:
    """A stored CLOSED index option that left the account with no exit fill on or after its expiry day and has no
    fills-based P&L."""
    return (pos.get("_row_status", pos.get("status")) == "CLOSED" and pos.get("kind") == "OPTION"
            and pos.get("pnl_basis") == "UNKNOWN_NO_FILLS" and close_kind_of(pos) == NOT_IN_ACCOUNT
            and index_root(expiry_settlement.underlying_of(pos) or "") is not None
            and expiry_settlement.held_to_expiry({k: v for k, v in pos.items() if not k.startswith("_")}))


def figures(tracker, pos: dict) -> dict:
    """The leg as the Trades page reads it (the closed view): where it is dated, its exit, gross, charges and net."""
    clean = {k: v for k, v in pos.items() if not k.startswith("_")}
    view = tracker._closed_view(clean, tracker._costs_cfg(), None, {"events": {}, "links": {}, "matches": {}})
    return {"exit_at": view["exit_at"], "exit_price": view["exit_price"], "gross": view["gross_since_entry"],
            "charges": view["charges_since_entry"], "net": view["net_since_entry"],
            "why": view["net_since_entry_reason"], "charges_note": view.get("charges_since_entry_note")}


def plan_leg(tracker, client: httpx.Client, pos: dict, now: datetime, created_at: str) -> dict:
    """{ok, after} with the booked record, or {ok: False, reason}."""
    clean = {k: v for k, v in copy.deepcopy(pos).items() if not k.startswith("_")}
    expired = contract_expired(clean, now, tracker.cfg)
    if expired is None:
        return {"ok": False, "reason": "the contract's expiry day has not ended"}
    root = index_root(expiry_settlement.underlying_of(clean) or "")
    close = day_range.official_close(client, root, date.fromisoformat(expired["expiry"]), now,
                                     tracker_schedule(tracker.cfg))
    if close.get("price") is None:
        return {"ok": False, "reason": close["reason"]}
    previous = {k: clean.get(k) for k in KEPT}
    clean["expiry_close"] = close
    record = expiry_settlement.settlement_record(clean, day_end=expiry_settlement.parse_at(expired.get("day_end")),
                                                 costs=tracker._costs_cfg())
    fields, why = expiry_settlement.settled_fields(clean, record,
                                                   expired.get("ended_at") or expired.get("day_end"))
    if fields is None:
        return {"ok": False, "reason": why}
    clean.update(fields)
    clean.setdefault("repair_history", []).append({
        "type": "EXPIRY_SETTLEMENT_BOOKED", "at": created_at, "ticket": "T-4015", "plan": PLAN_VERSION,
        "previous": previous, "final_price": close["price"], "final_price_source": close["source"],
        "state": record["state"], "basis": expiry_settlement.BASIS})
    return {"ok": True, "after": clean}


def build_plan(records: list[dict], tracker, now: datetime) -> dict:
    """Every stored leg needing the repair: booked at its settlement with before / after figures, or why not."""
    legs, changes = [], []
    with httpx.Client(transport=tracker.transport, timeout=httpx.Timeout(5.0, connect=1.0)) as client:
        for pos in records:
            if not needs_repair(pos):
                continue
            row = {"id": pos["id"], "symbol": pos.get("tradingsymbol"), "before": figures(tracker, pos)}
            got = plan_leg(tracker, client, pos, now, now.isoformat())
            if not got["ok"]:
                legs.append({**row, "ok": False, "reason": got["reason"]})
                continue
            after = got["after"]
            assert not needs_repair(after)
            legs.append({**row, "ok": True, "after": figures(tracker, after)})
            changes.append({"id": pos["id"], "role": "EXPIRY_SETTLEMENT", "status_before": pos["_row_status"],
                            "status_after": "CLOSED", "closed_at_after": after["closed_at"],
                            "before": pos["_raw"], "after": carry_repair.dump(after)})
    return {"version": PLAN_VERSION, "created_at": now.isoformat(), "legs": legs, "changes": changes,
            "checksum": carry_repair.checksum(changes)}


def _line(tag: str, f: dict) -> str:
    return (f"{tag} closed {f['exit_at']}, exit {f['exit_price']}, gross {f['gross']}, charges {f['charges']}, "
            f"net {f['net']}" + (f" ({f['why']})" if f["net"] is None and f["why"] else "")
            + (" [entry charges are an estimate]" if f["charges_note"] else ""))


def report(plan: dict) -> list[str]:
    lines = [f"{PLAN_VERSION}: {len(plan['changes'])} leg(s) to book, checksum {plan['checksum']}"]
    for leg in plan["legs"]:
        pad = " " * len(leg["id"])
        lines.append(f"  {leg['id']} {leg['symbol']} " + _line("before:", leg["before"]))
        lines.append(f"  {pad} " + _line("after: ", leg["after"]) if leg["ok"] else f"  {pad} left alone: {leg['reason']}")
    return lines


def main(argv: list[str] | None = None, tracker=None) -> int:
    """``tracker``: the PersonalTracker whose calendar, costs and market-data transport are used (tests pass one with a
    mocked market-data); default one on the container's own database and environment."""
    def build(records: list[dict], now: datetime) -> tuple[dict, list[str]]:
        nonlocal tracker
        if tracker is None:
            from trades.personal_trades import PersonalTracker
            tracker = PersonalTracker(None)
        plan = build_plan(records, tracker, now)
        return plan, report(plan)

    return carry_repair.run_cli(argv, prog="trades.repair_expiry_settlement", doc=__doc__, version=PLAN_VERSION,
                                plan_prefix=PLAN_PREFIX, what="repair_expiry_settlement", build=build)


if __name__ == "__main__":
    sys.exit(main())
