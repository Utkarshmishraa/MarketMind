"""Stored personal fills (source PERSONAL): the broker_fills history with same-day FIFO pairs, and the Zerodha Console
tradebook CSV import into that store. Split out of broker_positions (17 Nov 2026, one role per module)."""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta, timezone

from shared.contracts.numeric import parse_number
from shared.observability.packed_read import packed_tuples

from src.services import trade_journal
from src.services.broker_positions import _env_float

from shared.session import IST   # T-2838: the one IST constant

CSV_REQUIRED = ("symbol", "trade_date", "exchange", "trade_type", "quantity", "price", "trade_id", "order_id",
                "order_execution_time")


def history(start: date, end: date, account: str) -> dict:
    """Stored fills between two IST session dates, with same-day FIFO closed pairs (trade_journal.closed_pairs)."""
    max_days = int(_env_float("PERSONAL_HISTORY_MAX_DAYS", 400))
    if end < start:
        raise ValueError("'to' is before 'from'")
    if (end - start).days > max_days:
        raise ValueError(f"range longer than {max_days} days (PERSONAL_HISTORY_MAX_DAYS)")
    conn = trade_journal.connection()
    try:
        rows = packed_tuples(conn, "SELECT session_date, payload FROM broker_fills WHERE account=? AND session_date BETWEEN ? AND ?"
                             " ORDER BY session_date", (account, start.isoformat(), end.isoformat()))   # T-4303: one SQLite step
    finally:
        conn.close()
    by_day: dict[str, list[dict]] = {}
    for session, payload in rows:
        by_day.setdefault(session, []).append(json.loads(payload))
    pairs, unmatched = [], 0
    for session, fills in sorted(by_day.items()):
        day_pairs = trade_journal.closed_pairs(fills)
        for pair in day_pairs:
            pair["session_date"] = session
        pairs.extend(day_pairs)
        matched = sum(p["quantity"] for p in day_pairs) * 2
        unmatched += sum(f["quantity"] for f in fills) - matched
    fills = [f for day in sorted(by_day) for f in by_day[day]]
    return {"status": "AVAILABLE", "source": "PERSONAL", "from": start.isoformat(), "to": end.isoformat(),
            "methodology_version": "same-day-fifo-v1", "fills": fills, "pairs": pairs,
            "sessions": sorted(by_day), "unmatched_quantity": unmatched,
            "gross_pnl": round(sum(p["gross_pnl"] for p in pairs), 2),
            "limitations": ["Kite's API returns only today's trades; earlier days come from local capture or a "
                            "Console tradebook import.",
                            "Pairs are same-day FIFO matches; overnight positions are not reconstructed (unmatched).",
                            "Gross P&L before brokerage, taxes and fees."]}


def _parse_csv_time(raw: str) -> datetime:
    value = raw.strip().replace("Z", "+00:00").replace(" ", "T", 1)
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt


def parse_tradebook(content: bytes) -> tuple[list[dict], list[str]]:
    """Zerodha Console tradebook CSV -> fills in the broker_fills shape. Bad rows are reported, never guessed."""
    max_rows = int(_env_float("TRADEBOOK_IMPORT_MAX_ROWS", 50000))
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("tradebook must be UTF-8 CSV") from exc
    reader = csv.DictReader(io.StringIO(text))
    headers = {(h or "").strip().lower() for h in reader.fieldnames or []}
    missing = [c for c in CSV_REQUIRED if c not in headers]
    if missing:
        raise ValueError(f"not a Console tradebook: missing columns {', '.join(missing)}")
    fills, errors = [], []
    now = datetime.now(timezone.utc)
    for number, raw in enumerate(reader, start=2):
        if number - 1 > max_rows:
            raise ValueError(f"more than {max_rows} rows (TRADEBOOK_IMPORT_MAX_ROWS)")
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        try:
            side = row["trade_type"].upper()
            quantity, price = parse_number(row["quantity"]), parse_number(row["price"])
            if side not in {"BUY", "SELL"}:
                raise ValueError("trade_type must be buy or sell")
            if quantity is None or quantity <= 0 or quantity != int(quantity):
                raise ValueError("quantity must be a positive whole number")
            if price is None or price <= 0:
                raise ValueError("price must be positive")
            if not row["trade_id"] or not row["symbol"] or not row["exchange"]:
                raise ValueError("trade_id, symbol and exchange are required")
            at = _parse_csv_time(row["order_execution_time"])
            if at > now + timedelta(minutes=5):
                raise ValueError("execution time is in the future")
            if at.astimezone(IST).date().isoformat() != date.fromisoformat(row["trade_date"]).isoformat():
                raise ValueError("trade_date differs from order_execution_time")
            fills.append({"trade_id": row["trade_id"], "order_id": row["order_id"], "symbol": row["symbol"],
                          "exchange": row["exchange"].upper(), "product": row.get("product", ""), "side": side,
                          "quantity": int(quantity), "price": price, "at": at.astimezone(timezone.utc).isoformat(),
                          "source": "CONSOLE_CSV"})
        except (ValueError, KeyError) as exc:
            errors.append(f"row {number}: {exc}")
    return fills, errors


def import_tradebook(content: bytes, account: str) -> dict:
    """Store Console tradebook fills in broker_fills, deduplicated by trade_id (across sessions)."""
    max_bytes = int(_env_float("TRADEBOOK_IMPORT_MAX_BYTES", 5 * 1024 * 1024))
    if not content:
        raise ValueError("empty file")
    if len(content) > max_bytes:
        raise ValueError(f"file larger than {max_bytes} bytes (TRADEBOOK_IMPORT_MAX_BYTES)")
    fills, errors = parse_tradebook(content)
    if errors and not fills:
        raise ValueError("no valid rows: " + "; ".join(errors[:5]))
    inserted = duplicates = 0
    with trade_journal._lock:
        conn = trade_journal.connection()
        try:
            with conn:
                known = {r[0] for r in conn.execute("SELECT trade_id FROM broker_fills WHERE account=?", (account,))}
                for fill in fills:
                    if fill["trade_id"] in known:
                        duplicates += 1
                        continue
                    session = datetime.fromisoformat(fill["at"]).astimezone(IST).date().isoformat()
                    conn.execute("INSERT OR IGNORE INTO broker_fills VALUES (?,?,?,?)",
                                 (account, fill["trade_id"], session, json.dumps(fill)))
                    known.add(fill["trade_id"])
                    inserted += 1
        finally:
            conn.close()
    trade_journal._snapshots.clear()
    sessions = sorted({datetime.fromisoformat(f["at"]).astimezone(IST).date().isoformat() for f in fills})
    return {"status": "IMPORTED", "rows": len(fills) + len(errors), "inserted": inserted, "duplicates": duplicates,
            "rejected": len(errors), "errors": errors[:50], "sessions": sessions,
            "from": sessions[0] if sessions else None, "to": sessions[-1] if sessions else None}
