"""T-3752 (slice 2 of 4, owner's Sep and early Oct trades are in no store): read the Zerodha Console Tradebook CSVs the owner
drops in an inbox folder and pair them into round trips, read-only and kept on this PC.

* Input: every ``*.csv`` of the inbox folder, in the columns Console documents for Reports > Tradebook (the reader and its
  source are trades/console_compare.py: symbol, trade_date, exchange, trade_type, quantity, price, trade_id, order_id,
  order_execution_time; isin, segment, series and auction are accepted and unused). A file that does not read says which
  file, which row and why, and adds nothing (never half a file). The same trade_id in two files counts once.
* Pairing: first in, first out per (exchange, symbol) over all days, so a position carried overnight pairs with its exit
  on a later day. A BUY paired with a later SELL is a long trip, a SELL paired with a later BUY a short trip. Quantity left
  unpaired at the end is reported as ``open`` (the export ended before it closed), never guessed.
* Figures: ``gross_pnl`` is exit minus entry (short: entry minus exit) times quantity, BEFORE charges: the tradebook has no
  charge or product column, so no net figure is made up (labelled). Times are the order execution times.

Read-only on the inbox; the result is a plain dict (a JSON file with ``--out``). No broker call, no network, no order.
Run (from core, WSL or Windows python): ``python -m trades.console_import <inbox folder> [--out trips.json]``."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict, deque
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trades.console_compare import REQUIRED_COLUMNS, _fill, _trade_day

SOURCE = "Zerodha Console Tradebook CSV"
BASIS = ("gross, before charges: the tradebook has no charge column; first in, first out per contract over all days in "
         "the files; times are order execution times")


def read_file(path: Path) -> list[dict[str, Any]]:
    """One tradebook CSV as fills (day, exchange, symbol, side, quantity, price, trade_id, order_id, at). Raises ValueError
    naming the row that does not read: the caller drops the whole file."""
    fills = []
    with path.open("r", newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames:
            raise ValueError("no header row")
        names = {str(name or "").strip().lower(): name for name in reader.fieldnames}
        missing = [c for c in REQUIRED_COLUMNS if c not in names]
        if missing:
            raise ValueError(f"missing columns: {', '.join(missing)}")
        for line, raw in enumerate(reader, 2):
            try:
                day = _trade_day(raw.get(names["trade_date"], ""))
                fill = _fill(*(raw.get(names[c], "") for c in ("exchange", "symbol", "trade_type", "quantity", "price",
                                                               "trade_id", "order_id", "order_execution_time")), day)
                if not fill["exchange"] or not fill["symbol"]:
                    raise ValueError("exchange or symbol is empty")
            except ValueError as exc:
                raise ValueError(f"row {line}: {exc}") from exc
            fills.append(fill)
    return fills


def pair(fills: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(round trips, open lots) from fills of any days, first in first out per contract."""
    book: dict[tuple[str, str], deque] = defaultdict(deque)   # open lots: [side, quantity left, price, at, day]
    trips: list[dict[str, Any]] = []
    for f in sorted(fills, key=lambda x: (x["at"], x["trade_id"] or "")):
        key = (f["exchange"], f["symbol"])
        lots = book[key]
        left = f["quantity"]
        while left > 0 and lots and lots[0][0] != f["side"]:   # the fill closes the other side's oldest lot
            lot = lots[0]
            take = min(left, lot[1])
            sign = 1 if lot[0] == "BUY" else -1
            gross = sign * (f["price"] - lot[2]) * take
            held = (datetime.fromisoformat(f["at"]) - datetime.fromisoformat(lot[3])).total_seconds() / 60
            trips.append({"exchange": key[0], "symbol": key[1], "side": "LONG" if sign > 0 else "SHORT", "quantity": take,
                          "entry_price": float(lot[2]), "exit_price": float(f["price"]), "entry_at": lot[3],
                          "exit_at": f["at"], "entry_day": lot[4], "exit_day": f["day"],
                          "hold_minutes": round(held, 1), "gross_pnl": float(round(gross, 2))})
            lot[1] -= take
            left -= take
            if lot[1] == 0:
                lots.popleft()
        if left > 0:
            lots.append([f["side"], left, f["price"], f["at"], f["day"]])
    rest = [{"exchange": k[0], "symbol": k[1], "side": "LONG" if lot[0] == "BUY" else "SHORT", "quantity": lot[1],
             "entry_price": float(lot[2]), "entry_at": lot[3], "entry_day": lot[4]}
            for k, lots in sorted(book.items()) for lot in lots]
    return trips, rest


def import_inbox(folder: Path) -> dict[str, Any]:
    """Every CSV of ``folder``: {source, basis, files: [{name, fills}], errors: [{name, why}], trips, open, summary}."""
    files, errors, fills, seen = [], [], [], set()
    for path in sorted(Path(folder).glob("*.csv")):
        try:
            rows = read_file(path)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            errors.append({"name": path.name, "why": str(exc)})
            continue
        fresh = [r for r in rows if not r["trade_id"] or (r["exchange"], r["trade_id"]) not in seen]
        seen |= {(r["exchange"], r["trade_id"]) for r in fresh if r["trade_id"]}
        fills += fresh
        files.append({"name": path.name, "fills": len(rows), "new_fills": len(fresh)})
    trips, rest = pair(fills)
    total = sum(Decimal(str(t["gross_pnl"])) for t in trips)
    return {"source": SOURCE, "basis": BASIS, "files": files, "errors": errors, "trips": trips, "open": rest,
            "summary": {"fills": len(fills), "trips": len(trips), "open_lots": len(rest), "gross_pnl": float(total),
                        "first_day": min((f["day"] for f in fills), default=None),
                        "last_day": max((f["day"] for f in fills), default=None)}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pair Zerodha Console tradebook CSVs of an inbox folder into round trips "
                                                 "(read-only, gross before charges)")
    parser.add_argument("inbox", type=Path)
    parser.add_argument("--out", type=Path, help="write the result as JSON here (default: print the summary)")
    args = parser.parse_args(argv)
    if not args.inbox.is_dir():
        print(f"not a folder: {args.inbox}", file=sys.stderr)
        return 2
    result = import_inbox(args.inbox)
    if args.out:
        args.out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({**result["summary"], "files": len(result["files"]), "files_not_read": result["errors"]}, indent=1))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
