"""T-2389: audited one-time repair of a delivery (CNC) sale from holdings that the Tracker stored as a short.

Live 29-30 Oct (JPL): 6 shares held at avg 1119 were sold at 1420 (Kite positions CNC -6). The Tracker stored the sale
as an OPEN SHORT (record de2f56b38fe9) and the 30 Oct 09:00 read closed it with no P&L (UNKNOWN_NO_FILLS, exit = last
polled price). Since T-2389 the Tracker records such a sale as a CLOSED "sold from holdings" leg (delivery.py); this
rewrites the one stored record the same way, in place (one record, its id kept), with the leg built by the Tracker's own
code: fills_basis.build_legs over the record's session fills from the server's captured broker fills, the sold
quantity seeded as a carried lot at the holding's average, then PersonalTracker._close_fields. The previous fields are
kept in ``repair_history``. Nothing is guessed:
  * the record must be an equity delivery (CNC) SELL record without a close kind;
  * the holding's average is given by the owner (from the Holdings read of the day before settlement: the sold
    shares leave Kite's holdings at settlement, so it cannot be re-read afterwards);
  * the session's fills of the contract must net to exactly the record's sold quantity and build ONE closed leg.
Pure functions; the CLI is scripts/repair_carried_legs.py --holdings-sale (dry run by default)."""
from __future__ import annotations

import json
from datetime import datetime

from trade_tracker import delivery, fills_basis
from trade_tracker.carry_repair import _day, checksum, dump, session_day

PLAN_VERSION = "T-2389/1"


def plan_holdings_sale(records: list[dict], fills: list[dict], position_id: str, holding_average: float,
                       created_at: str) -> dict:
    """The plan for one record (carry_repair's plan shape: `changes` with before / after payloads and a checksum), or
    a refusal (`ok` False, `reason`, no changes)."""
    from trade_tracker.personal_trades import PersonalTracker

    body = {"version": PLAN_VERSION, "created_at": created_at, "position_id": position_id,
            "holding_average": holding_average, "changes": []}

    def refuse(reason: str) -> dict:
        body.update(ok=False, reason=reason, checksum=checksum([]))
        return body

    pos = next((r for r in records if r.get("id") == position_id), None)
    if pos is None:
        return refuse("no record with this id")
    if pos.get("close_kind") == delivery.SOLD_FROM_HOLDINGS:
        return refuse("already a sale from holdings: nothing to repair")
    if not delivery.is_delivery(pos) or pos.get("side") != "SELL" or pos.get("_row_status") not in ("OPEN", "CLOSED"):
        return refuse("not an equity delivery (CNC) SELL record that is OPEN or CLOSED")
    if not holding_average or holding_average <= 0:
        return refuse("the holding's average price must be positive")
    key, session = pos["position_key"], session_day(pos)
    day_fills = sorted([f for f in fills if fills_basis.contract_key(f) == key and _day(f["at"]) == session],
                       key=lambda f: (f["at"], str(f.get("trade_id"))))
    sold = sum(f["quantity"] for f in day_fills if f["side"] == "SELL") - \
        sum(f["quantity"] for f in day_fills if f["side"] == "BUY")
    quantity = abs(int(pos.get("quantity") or 0))
    if not day_fills or sold != quantity:
        return refuse(f"the {session} fills of {key} sell {sold} net, the record holds {quantity}")
    legs = fills_basis.build_legs(day_fills, {key: {"quantity": quantity, "price": float(holding_average),
                                                    "basis": delivery.HOLDINGS_AVERAGE_BASIS}}).get(key) or []
    if len(legs) != 1 or legs[0]["status"] != "CLOSED" or not legs[0]["carried"]:
        return refuse("the fills do not build one closed sale from holdings")
    leg = {**legs[0], "session": session, "carry_quantity": quantity, "carry_price": float(holding_average),
           "carry_prev_close": None, "close_kind": delivery.SOLD_FROM_HOLDINGS,
           "holding": {"quantity": None, "sold_quantity": quantity, "average_price": float(holding_average),
                       "exchange": pos.get("exchange"), "source": "OWNER_REPAIR_INPUT (T-2389)"}}
    after = {k: v for k, v in pos.items() if not k.startswith("_")}
    previous = {k: pos.get(k) for k in ("status", "side", "quantity", "avg_price", "entry_price", "exit_price",
                                         "exit_price_basis", "realised", "pnl_basis", "closed_at", "leg_no", "carried")}
    after["side"] = leg["side"]
    PersonalTracker._close_fields(after, leg, datetime.fromisoformat(created_at))
    after.setdefault("repair_history", []).append({
        "type": "DELIVERY_SALE_FROM_HOLDINGS", "at": created_at, "ticket": "T-2389", "plan": PLAN_VERSION,
        "reason": "a delivery (CNC) sale from holdings stored as a short before T-2389", "previous": previous})
    changes = [{"id": pos["id"], "role": "HOLDINGS_SALE", "status_before": pos["_row_status"], "status_after": "CLOSED",
                "closed_at_after": after["closed_at"], "before": pos["_raw"], "after": dump(after)}]
    body.update(ok=True, reason=None, changes=changes, checksum=checksum(changes),
                leg={"quantity": quantity, "entry": float(holding_average), "exit": leg["exit_avg"],
                     "realised": leg["realised"], "closed_at": leg["exit_at"]})
    return body


def summary(plan: dict) -> list[str]:
    if not plan.get("ok"):
        return [f"REFUSED {plan['position_id']}: {plan['reason']}"]
    leg = plan["leg"]
    return [f"SALE FROM HOLDINGS {plan['position_id']}: {leg['quantity']} shares, entry {leg['entry']} (holding average)"
            f", exit {leg['exit']}, realised {leg['realised']}, closed {leg['closed_at']}",
            f"checksum {plan['checksum']}", json.dumps({"records_to_change": len(plan["changes"])})]
