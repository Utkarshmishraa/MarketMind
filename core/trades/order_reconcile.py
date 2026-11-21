"""Stage 0 of D-015 (owner 21 Nov 2026: approved, stage 0 only): the reconciliation PLAN, as pure code.

It compares MarketMind's own record of orders with a broker's order book and names every difference. At stage 0 it runs ONLY
on the dry-run record (trades/dry_run_book.py ``reconcile_day``) against the SIMULATED order book that same record implies;
no broker order book is read and nothing is sent. The same function is what stage 1 would run against Kite's order book
(docs/ARCHITECTURE.md section 14.5), so the matching is the code that was exercised first.

Matching is by ``tag`` (Kite: alphanumeric, at most 20 characters; MarketMind's tags start with MM). Findings:
  UNKNOWN_ORDER   a broker order with a MarketMind tag and no record (an orphan)
  MISSING_ORDER   a record with no broker order (after the grace period; inside it the record is still PENDING)
  DUPLICATE       two broker orders, or two records, with one tag
  MISMATCH        the same tag, a different symbol, side, quantity, price or status
Any finding other than PENDING halts new orders (``halt``): an unresolved difference is never ignored."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from shared.contracts.numeric import parse_number

TAG_PREFIX = "MM"
UNKNOWN_ORDER, MISSING_ORDER, DUPLICATE, MISMATCH, PENDING = "UNKNOWN_ORDER", "MISSING_ORDER", "DUPLICATE", "MISMATCH", "PENDING"
COMPARED = ("tradingsymbol", "transaction_type", "quantity", "price", "status")
TEXT = {
    UNKNOWN_ORDER: "the broker has an order with our tag that we have no record of",
    MISSING_ORDER: "we recorded an order the broker does not have",
    DUPLICATE: "one tag is on more than one order",
    MISMATCH: "the broker's order differs from our record",
    PENDING: "recorded, not at the broker yet (inside the grace period)",
}


def _same(field: str, ours: Any, theirs: Any) -> bool:
    if field in ("quantity", "price"):
        a, b = parse_number(ours), parse_number(theirs)
        return a is not None and b is not None and abs(a - b) < 1e-9
    return str(ours or "").upper() == str(theirs or "").upper()


def _by_tag(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(str(row.get("tag") or ""), []).append(row)
    return out


def reconcile(records: list[dict], broker_orders: list[dict], now: datetime, *, grace_seconds: float = 30.0) -> dict:
    """``records``: our orders {tag, tradingsymbol, transaction_type, quantity, price, status, sent_at (aware datetime)};
    ``broker_orders``: the broker's order book rows (same keys, plus order_id). Returns {clean, halt, findings, counts}."""
    ours, theirs = _by_tag(records), _by_tag(broker_orders)
    findings: list[dict] = []

    def add(kind: str, tag: str, detail: str, **extra: Any) -> None:
        findings.append({"kind": kind, "tag": tag, "detail": detail, "text": TEXT[kind], **extra})

    for tag in sorted(set(ours) | set(theirs)):
        mine, broker = ours.get(tag, []), theirs.get(tag, [])
        if not tag:
            continue                          # an order with no tag at all is not ours to judge (placed by hand)
        if len(mine) > 1 or len(broker) > 1:
            add(DUPLICATE, tag, f"{len(mine)} records and {len(broker)} broker orders carry this tag")
            continue
        if broker and not mine:
            if tag.startswith(TAG_PREFIX):
                add(UNKNOWN_ORDER, tag, f"broker order {broker[0].get('order_id')} has no record")
            continue                          # another tag: placed by hand or by another tool, not ours
        if mine and not broker:
            sent = mine[0].get("sent_at")
            waited = (now - sent).total_seconds() if isinstance(sent, datetime) and sent.tzinfo else None
            if waited is not None and waited < grace_seconds:
                add(PENDING, tag, f"sent {waited:.0f} s ago, grace {grace_seconds:g} s")
            else:
                add(MISSING_ORDER, tag, "no order at the broker with this tag")
            continue
        diff = [f for f in COMPARED if not _same(f, mine[0].get(f), broker[0].get(f))]
        if diff:
            add(MISMATCH, tag, "; ".join(f"{f}: ours {mine[0].get(f)!r}, broker {broker[0].get(f)!r}" for f in diff),
                fields=diff, order_id=broker[0].get("order_id"))
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["kind"]] = counts.get(f["kind"], 0) + 1
    unresolved = [f for f in findings if f["kind"] != PENDING]
    return {"clean": not findings, "halt": bool(unresolved), "findings": findings, "counts": counts,
            "records": len(records), "broker_orders": len(broker_orders), "grace_seconds": grace_seconds,
            "plan_label": "RECONCILIATION PLAN: pure comparison; at stage 0 it runs on the dry-run record only"}
