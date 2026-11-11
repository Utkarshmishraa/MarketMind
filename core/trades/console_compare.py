"""Compare one Zerodha Console Tradebook CSV day with the Tracker's stored fills.

Console documents that Reports > Tradebook exports the selected segment and date range as CSV/XLSX; see
https://support.zerodha.com/category/console/reports/other-queries/articles/where-can-i-see-all-the-trades-i-ve-taken-for-a-particular-period
(read 17 Oct 2026). This reader consumes the export columns symbol, trade_date, exchange, trade_type, quantity, price,
trade_id, order_id and order_execution_time; isin, segment, series and auction are accepted but not used. The CSV does
not carry product or charge columns, so product is matched from Tracker fill evidence and charges are labelled as the
Tracker's existing estimate model, not broker-reported charges.

This command is read-only: it selects personal_positions from the Tracker store (tracker.sqlite3, owned by trades; path
TRACKER_DB_PATH as the trades service reads it) through trades' own TradeRepository.connect() and never writes to it.
T-3005: it used to open the broker's wealth database (news.db) in-process, a cross-service read of a store that has no
personal_positions table. It neither calls a broker nor changes an order.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from shared.data_dirs import TRADES_DATA_DIR
from trades import fills_basis
from trades.storage import TradeRepository

from shared.session import IST
UTC = timezone.utc
REQUIRED_COLUMNS = ("symbol", "trade_date", "exchange", "trade_type", "quantity", "price", "trade_id", "order_id",
                    "order_execution_time")


def tracker_db_path() -> Path:
    """The Tracker store the trades service reads (trades/api.py: TRACKER_DB_PATH, default the trades data folder)."""
    return Path(os.getenv("TRACKER_DB_PATH") or str(TRADES_DATA_DIR / "tracker.sqlite3")).expanduser()


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("--day must be YYYY-MM-DD") from exc


def _trade_day(value: str) -> str:
    raw = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"unrecognized trade date {raw!r}")


def _number(value: Any, field: str, *, integer: bool = False) -> int | Decimal:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError) as exc:
        raise ValueError(f"invalid {field}: {value!r}") from exc
    if not number.is_finite() or (integer and number != number.to_integral_value()):
        raise ValueError(f"invalid {field}: {value!r}")
    return int(number) if integer else number


def _utc(value: Any, day: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("order_execution_time is empty")
    try:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            parsed = datetime.combine(_day(day), time.fromisoformat(raw))
    except ValueError as exc:
        raise ValueError(f"invalid order_execution_time: {raw!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed.astimezone(UTC).isoformat()


def _fill(exchange: Any, symbol: Any, side: Any, quantity: Any, price: Any, trade_id: Any, order_id: Any,
          at: Any, day: str) -> dict[str, Any]:
    normalized_side = str(side or "").strip().upper()
    if normalized_side in {"BUY", "B"}:
        normalized_side = "BUY"
    elif normalized_side in {"SELL", "S"}:
        normalized_side = "SELL"
    else:
        raise ValueError(f"unrecognized trade_type {side!r}")
    return {"day": day, "exchange": str(exchange or "").strip().upper(),
            "symbol": str(symbol or "").strip().upper(), "side": normalized_side,
            "quantity": _number(quantity, "quantity", integer=True), "price": _number(price, "price"),
            "trade_id": str(trade_id or "").strip() or None, "order_id": str(order_id or "").strip() or None,
            "at": _utc(at, day)}


def _read_console(path: Path, selected_day: str) -> dict[tuple[str, str], list[dict[str, Any]]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    with path.open("r", newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError("tradebook CSV has no header row")
        names = {str(name or "").strip().lower(): name for name in reader.fieldnames}
        missing = [name for name in REQUIRED_COLUMNS if name not in names]
        if missing:
            raise ValueError(f"tradebook CSV is missing required columns: {', '.join(missing)}")
        for line, raw in enumerate(reader, 2):
            row_day = _trade_day(raw.get(names["trade_date"], ""))
            if row_day != selected_day:
                continue
            fill = _fill(*(raw.get(names[name], "") for name in
                           ("exchange", "symbol", "trade_type", "quantity", "price", "trade_id", "order_id",
                            "order_execution_time")), row_day)
            if not fill["exchange"] or not fill["symbol"]:
                raise ValueError(f"tradebook row {line} is missing exchange or symbol")
            grouped[(fill["exchange"], fill["symbol"])].append(fill)
    return grouped


def _position_day(pos: dict[str, Any]) -> str | None:
    raw = pos.get("session_date") or pos.get("closed_at") or pos.get("first_seen")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=IST)
        return parsed.astimezone(IST).date().isoformat()
    except ValueError:
        try:
            return _trade_day(str(raw)[:10])
        except ValueError:
            return None


def _read_tracker(selected_day: str) -> dict[tuple[str, str], list[dict[str, Any]]]:
    path = tracker_db_path()
    if not path.is_file():
        raise FileNotFoundError(f"Tracker database does not exist: {path}")
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    try:
        with TradeRepository(path).connect() as conn:
            rows = conn.execute("SELECT payload FROM personal_positions").fetchall()
        for (payload,) in rows:
            pos = json.loads(payload)
            if pos.get("status") not in {"OPEN", "CLOSED"} or pos.get("source", "PERSONAL") != "PERSONAL":
                continue
            if _position_day(pos) != selected_day and pos.get("carried_into") != selected_day:
                continue
            exchange = str(pos.get("exchange") or "").strip().upper()
            symbol = str(pos.get("tradingsymbol") or pos.get("symbol") or "").strip().upper()
            if exchange and symbol:
                grouped[(exchange, symbol)].append(pos)
    except sqlite3.OperationalError as exc:
        raise ValueError("Tracker database has no readable personal_positions table") from exc
    return grouped


def _db_fill(pos: dict[str, Any], raw: dict[str, Any], selected_day: str) -> dict[str, Any] | None:
    at = raw.get("time") or raw.get("at")
    if not at:
        return None
    try:
        parsed = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=IST)
        day = parsed.astimezone(IST).date().isoformat()
        if day != selected_day:
            return None
        return _fill(pos.get("exchange"), pos.get("tradingsymbol") or pos.get("symbol"), raw.get("side"),
                     raw.get("qty", raw.get("quantity")), raw.get("price"), raw.get("trade_id"),
                     raw.get("order_id"), at, day)
    except (ValueError, TypeError):
        return None


def _fill_meta(fill: dict[str, Any]) -> tuple[Any, ...]:
    return fill["at"], fill["side"], fill["price"], fill.get("order_id")


def _group_fills(fills: list[dict[str, Any]], *, by_id: bool) -> dict[Any, tuple[tuple[Any, ...], int]]:
    grouped: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for fill in fills:
        identity = fill.get("trade_id") if by_id else _fill_meta(fill)
        if identity is not None:
            grouped[identity].append(fill)
    return {identity: (tuple(sorted({_fill_meta(row) for row in values}, key=repr)),
                       sum(int(row["quantity"]) for row in values))
            for identity, values in grouped.items()}


def _fill_reasons(console: list[dict[str, Any]], tracker: list[dict[str, Any]]) -> list[str]:
    reasons = []
    console_ids = _group_fills([f for f in console if f.get("trade_id")], by_id=True)
    tracker_ids = _group_fills([f for f in tracker if f.get("trade_id")], by_id=True)
    for trade_id in sorted(console_ids.keys() & tracker_ids.keys()):
        (c_meta, c_qty), (t_meta, t_qty) = console_ids[trade_id], tracker_ids[trade_id]
        if c_meta != t_meta:
            reasons.append(f"fill {trade_id} differs in time, side, price or order ID")
        elif c_qty != t_qty:
            reasons.append(f"fill {trade_id} quantity differs (Console {c_qty}, Tracker {t_qty})")
    c_only = console_ids.keys() - tracker_ids.keys()
    t_only = tracker_ids.keys() - console_ids.keys()
    if c_only:
        reasons.append(f"Console has {len(c_only)} fill(s) missing from Tracker")
    if t_only:
        reasons.append(f"Tracker has {len(t_only)} fill(s) missing from Console")
    no_id_console = _group_fills([f for f in console if not f.get("trade_id")], by_id=False)
    no_id_tracker = _group_fills([f for f in tracker if not f.get("trade_id")], by_id=False)
    if no_id_console != no_id_tracker:
        reasons.append("fill rows without trade IDs differ")
    return reasons


def _rebuild_gross(fills: list[dict[str, Any]]) -> float:
    internal = [{"exchange": f["exchange"], "symbol": f["symbol"], "product": "COMPARE",
                 "side": f["side"], "quantity": f["quantity"], "price": float(f["price"]),
                 "trade_id": f.get("trade_id"), "order_id": f.get("order_id"), "at": f["at"]} for f in fills]
    legs = fills_basis.build_legs(internal)
    return round(sum(leg["realised"] for values in legs.values() for leg in values), 2)


def _charge_model(fills: list[dict[str, Any]], positions: list[dict[str, Any]], costs: dict | None) -> float | None:
    product_for_id: dict[str, set[tuple[str, str]]] = defaultdict(set)
    products: set[tuple[str, str]] = set()
    db_rows = []
    for pos in positions:
        product, kind = str(pos.get("product") or ""), str(pos.get("kind") or "")
        if not product or not kind:
            continue
        products.add((product, kind))
        db_rows.append((pos, product, kind))
        for raw in pos.get("fill_list") or []:
            trade_id = str(raw.get("trade_id") or "")
            if trade_id:
                product_for_id[trade_id].add((product, kind))
    if not fills or not products:
        return None
    if len(products) == 1:
        fallback = next(iter(products))
    else:
        fallback = None
    by_product: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for f in fills:
        mapped = product_for_id.get(str(f.get("trade_id") or ""), set()) if f.get("trade_id") else set()
        choice = next(iter(mapped)) if len(mapped) == 1 else fallback
        if choice is None:
            return None
        product, kind = choice
        by_product[choice].append({"exchange": f["exchange"], "symbol": f["symbol"], "product": product,
                                   "side": f["side"], "quantity": f["quantity"], "price": float(f["price"]),
                                   "trade_id": f.get("trade_id"), "order_id": f.get("order_id"), "at": f["at"]})
    total = 0.0
    for (product, kind), raw_fills in by_product.items():
        legs = fills_basis.build_legs(raw_fills)
        for values in legs.values():
            for leg in values:
                charge = fills_basis.leg_charges({**leg, "kind": kind, "product": product}, costs)
                if charge.get("total") is None:
                    return None
                total += float(charge["total"])
    return round(total, 2)


def _tracker_charges(positions: list[dict[str, Any]], costs: dict | None) -> float | None:
    total = 0.0
    if not positions:
        return None
    for pos in positions:
        charge = fills_basis.leg_charges(pos, costs)
        if charge.get("total") is None:
            return None
        total += float(charge["total"])
    return round(total, 2)


def compare_tradebook(csv_path: str | Path, day: str) -> list[dict[str, Any]]:
    """Return a plain-data comparison row for each exchange/contract on the selected day."""
    selected_day = _day(day).isoformat()
    console = _read_console(Path(csv_path), selected_day)
    tracker = _read_tracker(selected_day)
    from option_charges import load_costs

    costs = load_costs()
    rows = []
    for key in sorted(console.keys() | tracker.keys()):
        con_fills = console.get(key, [])
        positions = tracker.get(key, [])
        db_fills = [f for pos in positions for raw in (pos.get("fill_list") or [])
                    if (f := _db_fill(pos, raw, selected_day)) is not None]
        reasons = _fill_reasons(con_fills, db_fills)
        carried = any(pos.get("carried") or pos.get("carried_into") == selected_day for pos in positions)
        if carried:
            con_gross = db_gross = None
            reasons.append("carried-leg realised P&L and charges need the previous-close basis, unavailable in a Tradebook CSV")
        else:
            con_gross = _rebuild_gross(con_fills)
            db_values = [pos.get("realised") for pos in positions]
            db_gross = None if not db_values or any(v is None for v in db_values) else round(sum(float(v) for v in db_values), 2)
        if db_gross is None:
            if not carried:
                reasons.append("Tracker realised P&L is unavailable")
        elif abs(con_gross - db_gross) >= 0.01:
            reasons.append(f"realised P&L differs (Console fills {con_gross:.2f}, Tracker {db_gross:.2f})")
        con_charges = None if carried else _charge_model(con_fills, positions, costs)
        db_charges = None if carried else _tracker_charges(positions, costs)
        if con_charges is None or db_charges is None:
            if not carried:
                reasons.append("modelled charges are unavailable from the stored product/fill evidence")
        elif abs(con_charges - db_charges) >= 0.01:
            reasons.append(f"modelled charges differ (Console fills {con_charges:.2f}, Tracker {db_charges:.2f})")
        con_net = None if con_charges is None else round(con_gross - con_charges, 2)
        db_net = None if db_gross is None or db_charges is None else round(db_gross - db_charges, 2)
        rows.append({"contract": f"{key[0]}|{key[1]}", "console_fills": len(con_fills), "tracker_fills": len(db_fills),
                     "console_charges": con_charges, "tracker_charges": db_charges,
                     "console_realised": con_gross, "tracker_realised": db_gross, "console_net": con_net,
                     "tracker_net": db_net, "status": "UNAVAILABLE" if carried else "MISMATCH" if reasons else "MATCH",
                     "reasons": reasons})
    return rows


def _amount(value: Any) -> str:
    return "—" if value is None else f"₹{float(value):,.2f}"


def render_table(rows: list[dict[str, Any]], day: str) -> str:
    headers = ("Day", "Contract", "Console / Tracker fills", "Console / Tracker charges¹",
               "Console / Tracker realised", "Console / Tracker net", "Result")
    data = [[day, row["contract"], f"{row['console_fills']} / {row['tracker_fills']}",
             f"{_amount(row['console_charges'])} / {_amount(row['tracker_charges'])}",
             f"{_amount(row['console_realised'])} / {_amount(row['tracker_realised'])}",
             f"{_amount(row['console_net'])} / {_amount(row['tracker_net'])}", row["status"]]
            for row in rows]
    widths = [max([len(headers[i]), *(len(r[i]) for r in data)]) for i in range(len(headers))]
    lines = [" | ".join(headers[i].ljust(widths[i]) for i in range(len(headers))),
             "-+-".join("-" * width for width in widths)]
    lines.extend(" | ".join(row[i].ljust(widths[i]) for i in range(len(row))) for row in data)
    if not data:
        lines.append(f"No Console or Tracker fills for {day}.")
    lines.extend(["", "¹ Charges are estimated with the Tracker model; the Console Tradebook CSV has no charge columns."])
    for row in rows:
        if row["reasons"]:
            lines.append(f"{row['contract']}: " + "; ".join(row["reasons"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare a Zerodha Console Tradebook CSV day with Tracker records.")
    parser.add_argument("tradebook_csv", type=Path)
    parser.add_argument("--day", required=True, help="session date, YYYY-MM-DD")
    args = parser.parse_args(argv)
    try:
        rows = compare_tradebook(args.tradebook_csv, args.day)
    except (OSError, sqlite3.Error, ValueError, json.JSONDecodeError) as exc:
        print(f"Could not compare tradebook: {exc}", file=sys.stderr)
        return 2
    print(render_table(rows, _day(args.day).isoformat()))
    return 0 if all(row["status"] == "MATCH" for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
