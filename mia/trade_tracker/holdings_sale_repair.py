"""T-2389: a delivery (CNC) sale from holdings that the Tracker stored as a short becomes the closed sale.

Live 29-30 Oct (JPL): 6 shares held at avg 1119 were sold at 1420 (Kite positions CNC -6). The Tracker stored the sale
as an OPEN SHORT (record de2f56b38fe9) and the 30 Oct 09:00 read closed it with no P&L (UNKNOWN_NO_FILLS, exit = last
polled price). Since T-2389 the Tracker records such a sale as a CLOSED "sold from holdings" leg (delivery.py). The rule
here (``sale_leg``) rewrites a stored record the same way, in place (one record, its id kept), with the leg built by the
Tracker's own code: fills_basis.build_legs over the record's session fills from the server's captured broker fills, the
sold quantity seeded as a carried lot at the holding's average, then PersonalTracker._close_fields; the previous fields
are kept in ``repair_history``. Nothing is guessed:
  * the record must be an equity delivery (CNC) SELL record without a close kind (``not_a_stored_sale``);
  * the session's fills of the contract must net to exactly the record's sold quantity and build ONE closed leg.

The Tracker applies it itself at every account read (PersonalTracker._repair_stored_sales, the holding's average from
the server's holdings read while Kite still lists the holding). When it cannot (the sold shares left Kite's holdings at
settlement), the record is marked NOT_REPAIRABLE and this module's CLI takes the owner's average, run INSIDE the trades
container against its volume (docs/COMMANDS.md): a dry run writes the plan, --apply takes a backup and applies it.

    python -m trade_tracker.holdings_sale_repair --record <id> --holding-average <price>
    python -m trade_tracker.holdings_sale_repair --apply --plan <plan.json>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen

from trade_tracker import carry_repair, delivery, fills_basis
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
    if not holding_average or holding_average <= 0:
        return refuse("the holding's average price must be positive")
    holding = {"quantity": None, "sold_quantity": abs(int(pos.get("quantity") or 0)),
               "average_price": float(holding_average), "exchange": pos.get("exchange"),
               "source": "OWNER_REPAIR_INPUT (T-2389)"}
    leg, reason = sale_leg(pos, fills, holding)
    if leg is None:
        return refuse(reason)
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
                leg={"quantity": leg["carry_quantity"], "entry": float(holding_average), "exit": leg["exit_avg"],
                     "realised": leg["realised"], "closed_at": leg["exit_at"]})
    return body


def not_a_stored_sale(pos: dict) -> str | None:
    """Why a stored record is NOT a delivery sale from holdings stored as a short (None = it is one to repair)."""
    if pos.get("close_kind") == delivery.SOLD_FROM_HOLDINGS:
        return "already a sale from holdings: nothing to repair"
    status = pos.get("_row_status", pos.get("status"))
    if not delivery.is_delivery(pos) or pos.get("side") != "SELL" or status not in ("OPEN", "CLOSED"):
        return "not an equity delivery (CNC) SELL record that is OPEN or CLOSED"
    return None


def sale_leg(pos: dict, fills: list[dict], holding: dict) -> tuple[dict | None, str | None]:
    """(the closed "sold from holdings" leg of a stored delivery SELL record, None) or (None, why not). ``fills``: the
    server's captured fills (fills_basis.parse_fill shape; other contracts and sessions are ignored); ``holding``: the
    holding's facts with its ``average_price`` (the leg's entry). The record's session fills of the contract must net
    to exactly its sold quantity and build ONE closed leg carried from the holding (fills_basis.build_legs)."""
    why = not_a_stored_sale(pos)
    if why:
        return None, why
    average = holding.get("average_price")
    if not average or average <= 0:
        return None, "the holding's average price is unknown"
    key, session = pos["position_key"], session_day(pos)
    day_fills = sorted([f for f in fills if fills_basis.contract_key(f) == key and _day(f["at"]) == session],
                       key=lambda f: (f["at"], str(f.get("trade_id"))))
    sold = sum(f["quantity"] for f in day_fills if f["side"] == "SELL") -         sum(f["quantity"] for f in day_fills if f["side"] == "BUY")
    quantity = abs(int(pos.get("quantity") or 0))
    if not day_fills or sold != quantity:
        return None, f"the {session} fills of {key} sell {sold} net, the record holds {quantity}"
    legs = fills_basis.build_legs(day_fills, {key: {"quantity": quantity, "price": float(average),
                                                    "basis": delivery.HOLDINGS_AVERAGE_BASIS}}).get(key) or []
    if len(legs) != 1 or legs[0]["status"] != "CLOSED" or not legs[0]["carried"]:
        return None, "the fills do not build one closed sale from holdings"
    return {**legs[0], "session": session, "carry_quantity": quantity, "carry_price": float(average),
            "carry_prev_close": None, "close_kind": delivery.SOLD_FROM_HOLDINGS, "holding": holding}, None


def summary(plan: dict) -> list[str]:
    if not plan.get("ok"):
        return [f"REFUSED {plan['position_id']}: {plan['reason']}"]
    leg = plan["leg"]
    return [f"SALE FROM HOLDINGS {plan['position_id']}: {leg['quantity']} shares, entry {leg['entry']} (holding average)"
            f", exit {leg['exit']}, realised {leg['realised']}, closed {leg['closed_at']}",
            f"checksum {plan['checksum']}", json.dumps({"records_to_change": len(plan["changes"])})]


def _session_fills(server_base: str, session: str) -> list[dict]:
    """The server's stored broker fills of ``session`` (read-only GET /broker/kite/trade-journal?session_date=, inside
    the stack). Every fill must parse."""
    if urlparse(server_base).hostname not in {"server", "127.0.0.1", "localhost"}:
        raise SystemExit(f"refusing a non-local server base {server_base}")
    with urlopen(f"{server_base}/broker/kite/trade-journal?{urlencode({'session_date': session})}",
                 timeout=30) as response:   # noqa: S310 - the stack's own server
        body = json.loads(response.read().decode("utf-8"))
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        raise SystemExit("the server's trade journal read is not usable; nothing is planned")
    fills = [fills_basis.parse_fill(r) for r in body["items"]]
    if any(f is None for f in fills):
        raise SystemExit("an unusable broker fill was found; nothing is planned")
    return fills


def main(argv: list[str] | None = None) -> int:
    """The manual fallback, inside the trades container (TRACKER_DB_PATH: the tracker-state volume; the fills from the
    server by SERVER_API_BASE_URL). Dry run by default: reads the Tracker DB read-only and writes the plan (0600) under
    <tracker DB folder>/repairs; --apply --plan takes a backup there first (carry_repair.apply_with_backup)."""
    db = Path(os.getenv("TRACKER_DB_PATH") or "/var/lib/mia/tracker/tracker.sqlite3")
    ap = argparse.ArgumentParser(description="T-2389: a stored CNC sale from holdings -> the closed sale (dry run)")
    ap.add_argument("--tracker-db", default=db)
    ap.add_argument("--server-base", default=(os.getenv("SERVER_API_BASE_URL") or "http://server:8000").rstrip("/"))
    ap.add_argument("--out-dir", default=None, help="default: <tracker DB folder>/repairs")
    ap.add_argument("--record", default=None, help="id of the CNC sale record stored as a short")
    ap.add_argument("--holding-average", type=float, default=None, help="the holding's average price")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--plan", default=None, help="plan JSON written by the dry run (required with --apply)")
    args = ap.parse_args(argv)
    out = Path(args.out_dir) if args.out_dir else Path(args.tracker_db).parent / "repairs"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")   # two runs in one second never collide
    if args.apply:
        if not args.plan:
            ap.error("--apply needs --plan <file> from a dry run")
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        if plan.get("version") != PLAN_VERSION or not plan.get("ok"):
            raise SystemExit(f"not an accepted {PLAN_VERSION} plan")
        return carry_repair.apply_with_backup(args.tracker_db, plan, out, stamp, datetime.now(timezone.utc).isoformat())
    if not args.record or args.holding_average is None:
        ap.error("a dry run needs --record and --holding-average")
    conn = carry_repair.connect_ro(args.tracker_db)
    try:
        records = carry_repair.load_records(conn)
    finally:
        conn.close()
    pos = next((r for r in records if r.get("id") == args.record), None)
    fills = _session_fills(args.server_base, session_day(pos)) if pos else []
    plan = plan_holdings_sale(records, fills, args.record, args.holding_average,
                              datetime.now(timezone.utc).isoformat())
    print("\n".join(carry_repair.table(plan)))
    print("\n".join(summary(plan)))
    if not plan.get("ok"):
        return 1
    path = out / f"t2389-holdings-sale-plan-{stamp}.json"
    carry_repair.write_private(path, json.dumps(plan, indent=1, sort_keys=True))
    print(f"DRY RUN: nothing changed. Plan written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
