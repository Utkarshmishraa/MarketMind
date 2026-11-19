"""T-3370 (a): an append-only record of every Kite charges check of the owner's real fills, with the modelled charges
beside Kite's, so modelled vs Kite can be compared over time (Kite's ``/trades`` lists today's fills only: a day not
recorded on its own day cannot be checked later).

What is stored: each order row of market-data's ``GET /api/kite/charges/today`` (market_data/kite_charges.py: Kite's
charges calculation of the day's executed orders (its virtual contract note), against THE modelled charges of
option_charges) that Kite priced: status OK (both sides) or UNMODELLED (Kite only). One row per distinct observation of
an order (its account, its day, its order reference, quantity, average price and Kite total): a re-read of the same answer adds
nothing; an order that filled further during the day adds a new row and the report reads the latest. Never updated or
deleted (SQLite triggers refuse it). The order reference is market-data's one-way hash of Kite's order id, never the id.

T-4081: every row names its Kite ``account`` (market-data's answer names the account it priced, T-3849), and an order is
kept per (account, order reference): Kite's docs do not say an order id is unique across accounts, so the key never
assumes it. Rows kept before the column existed, and answers that name no account, carry ``account`` = "" (not
recorded: never guessed, the log is append-only so they cannot be filled in afterwards). An older file is rebuilt once
by ``_ensure`` (a schema change on this table: the data-integrity tests and an off-market deploy), all rows and ids kept.

Where: ``KITE_CHARGES_LOG_DB``, else ``kite-charges-checks.sqlite3`` beside the trade tracker database
(``TRACKER_DB_PATH``, default shared.data_dirs.TRADES_DATA_DIR). Connections through shared.observability.sqlite_pool
(WAL + busy_timeout). Written by the trades service each time the charges check is read (trades/kite_calcs.py).

Report:  python -m trades.kite_charges_log [--since YYYY-MM-DD] [--db PATH] [--json]
Read only: nothing here places, modifies or cancels an order; no Kite call is made by this module."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from shared.observability.sqlite_pool import pooled_connection
from trades.personal_rules import _fmt_rupees   # the one money formatter

ENV = "KITE_CHARGES_LOG_DB"
FILE = "kite-charges-checks.sqlite3"
PARTS = ("stt", "exchange", "sebi", "brokerage", "stamp_duty", "gst", "total")
STORED = ("OK", "UNMODELLED")
TABLE = """
CREATE TABLE IF NOT EXISTS kite_charges_checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, order_ref TEXT NOT NULL, recorded_at TEXT NOT NULL,
  exchange TEXT, tradingsymbol TEXT, transaction_type TEXT, product TEXT, quantity REAL NOT NULL,
  average_price REAL NOT NULL, status TEXT NOT NULL, kite_total REAL NOT NULL, model_total REAL, diff_total REAL,
  kite_json TEXT NOT NULL, model_json TEXT, source TEXT, account TEXT NOT NULL DEFAULT '',
  UNIQUE (account, day, order_ref, quantity, average_price, kite_total));
"""
GUARDS = """
CREATE INDEX IF NOT EXISTS kite_charges_checks_day ON kite_charges_checks(day, order_ref, id);
CREATE TRIGGER IF NOT EXISTS kite_charges_checks_no_update BEFORE UPDATE ON kite_charges_checks
  BEGIN SELECT RAISE(ABORT, 'kite_charges_checks is append-only (T-3370)'); END;
CREATE TRIGGER IF NOT EXISTS kite_charges_checks_no_delete BEFORE DELETE ON kite_charges_checks
  BEGIN SELECT RAISE(ABORT, 'kite_charges_checks is append-only (T-3370)'); END;
"""
SCHEMA = TABLE + GUARDS
OLD_COLUMNS = ("id", "day", "order_ref", "recorded_at", "exchange", "tradingsymbol", "transaction_type", "product",
               "quantity", "average_price", "status", "kite_total", "model_total", "diff_total", "kite_json",
               "model_json", "source")


def _ensure(conn) -> None:
    """The log's schema on ``conn``; a file made before T-4081 (no ``account`` column, its uniqueness without the
    account) is rebuilt once in ONE transaction: every row and id copied with account "" and the copy counted before
    the old table is dropped; any mismatch rolls the rebuild back and raises, the old table untouched. Idempotent."""
    columns = [r[1] for r in conn.execute("PRAGMA table_info(kite_charges_checks)")]
    if not columns or "account" in columns:
        conn.executescript(SCHEMA)
        return
    names = ", ".join(OLD_COLUMNS)
    conn.executescript(
        "BEGIN IMMEDIATE;\n"
        "DROP TRIGGER IF EXISTS kite_charges_checks_no_update;\n"
        "DROP TRIGGER IF EXISTS kite_charges_checks_no_delete;\n"
        "DROP INDEX IF EXISTS kite_charges_checks_day;\n"
        "ALTER TABLE kite_charges_checks RENAME TO kite_charges_checks_old;\n" + TABLE +
        f"INSERT INTO kite_charges_checks ({names}, account) SELECT {names}, '' "
        "FROM kite_charges_checks_old ORDER BY id;\n" + GUARDS)   # the transaction stays open
    kept = conn.execute("SELECT COUNT(*) FROM kite_charges_checks").fetchone()[0]
    had = conn.execute("SELECT COUNT(*) FROM kite_charges_checks_old").fetchone()[0]
    if kept != had:
        conn.rollback()
        raise RuntimeError(f"kite_charges_checks rebuild refused: {kept} of {had} rows copied")
    conn.execute("DROP TABLE kite_charges_checks_old")
    conn.commit()


def log_path() -> Path:
    moved = os.getenv(ENV, "").strip()
    if moved:
        return Path(moved).expanduser()
    from shared.data_dirs import TRADES_DATA_DIR
    tracker = os.getenv("TRACKER_DB_PATH", "").strip()
    folder = Path(tracker).expanduser().parent if tracker else Path(TRADES_DATA_DIR)
    return folder / FILE


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number == number and abs(number) != float("inf") else None


def rows_of(body: dict) -> list[dict]:
    """market-data's charges answer -> the rows to store (Kite priced, with an order reference). Pure."""
    day = str(body.get("fetched_at") or "")[:10]
    account = str(body.get("account") or "")   # T-4081: the Kite account market-data priced ("" = not named)
    out = []
    for r in body.get("orders") or []:
        if not isinstance(r, dict) or r.get("status") not in STORED or not r.get("order_ref") or not day:
            continue
        kite = r.get("kite") if isinstance(r.get("kite"), dict) else {}
        qty, price, kite_total = _num(r.get("quantity")), _num(r.get("average_price")), _num(kite.get("total"))
        if qty is None or price is None or kite_total is None:
            continue
        model = r.get("model") if isinstance(r.get("model"), dict) else None
        diff = r.get("diff") if isinstance(r.get("diff"), dict) else {}
        out.append({"account": account, "day": str(r.get("day") or day)[:10], "order_ref": str(r["order_ref"]),
                    "exchange": r.get("exchange"), "tradingsymbol": r.get("tradingsymbol"),
                    "transaction_type": r.get("transaction_type"), "product": r.get("product"), "quantity": qty,
                    "average_price": price, "status": r["status"], "kite_total": kite_total,
                    "model_total": _num((model or {}).get("total")), "diff_total": _num(diff.get("total")),
                    "kite_json": json.dumps({k: kite.get(k) for k in PARTS}, sort_keys=True),
                    "model_json": json.dumps({k: model.get(k) for k in PARTS}, sort_keys=True) if model else None,
                    "source": body.get("source")})
    return out


COLUMNS = ("account", "day", "order_ref", "exchange", "tradingsymbol", "transaction_type", "product", "quantity", "average_price",
           "status", "kite_total", "model_total", "diff_total", "kite_json", "model_json", "source")


def record(body: dict, path: Path | None = None, now: datetime | None = None) -> int:
    """Append the new observations of one charges answer; returns how many rows were added (0 for a repeat)."""
    rows = rows_of(body)
    if not rows:
        return 0
    at = (now or datetime.now(timezone.utc)).isoformat()
    marks = ",".join("?" * (len(COLUMNS) + 1))
    with pooled_connection(path or log_path(), busy_ms=5000, foreign_keys=False) as conn:
        _ensure(conn)
        before = conn.total_changes
        conn.executemany(f"INSERT OR IGNORE INTO kite_charges_checks ({', '.join(COLUMNS)}, recorded_at) "
                         f"VALUES ({marks})", [tuple(r[c] for c in COLUMNS) + (at,) for r in rows])
        added = conn.total_changes - before
    return added


def latest(path: Path | None = None, since: str | None = None) -> list[dict]:
    """The latest observation of each order (by account, day and order reference), oldest day first."""
    source = path or log_path()
    if not Path(source).is_file():
        return []
    with pooled_connection(source, busy_ms=5000, foreign_keys=False) as conn:
        _ensure(conn)
        rows = conn.execute(
            "SELECT * FROM kite_charges_checks WHERE id IN (SELECT MAX(id) FROM kite_charges_checks "
            "WHERE day >= ? GROUP BY account, day, order_ref) ORDER BY day, id", (since or "",)).fetchall()
    return [dict(r) for r in rows]


def _kind(row: dict) -> str:
    symbol, exchange = str(row.get("tradingsymbol") or ""), str(row.get("exchange") or "")
    if exchange in ("NFO", "BFO"):
        return "OPTION" if symbol.endswith(("CE", "PE")) else "FUTURE" if symbol.endswith("FUT") else "OTHER"
    return "EQUITY" if exchange in ("NSE", "BSE") else "OTHER"


def summary(rows: list[dict]) -> dict:
    """Modelled vs Kite over the recorded orders: per day, per segment and in all, with the per-part gap. Pure."""
    def bucket():
        return {"orders": 0, "unmodelled": 0, "kite_total": 0.0, "model_total": 0.0, "diff": 0.0,
                "parts_diff": {p: 0.0 for p in PARTS if p != "total"}}

    days, kinds, accounts, every = {}, {}, {}, bucket()
    for r in rows:
        for b in (days.setdefault(r["day"], bucket()), kinds.setdefault(_kind(r), bucket()),
                  accounts.setdefault(r.get("account") or "", bucket()), every):
            if r["status"] != "OK" or r["model_total"] is None:
                b["unmodelled"] += 1
                continue
            kite, model = json.loads(r["kite_json"]), json.loads(r["model_json"] or "{}")
            b["orders"] += 1
            b["kite_total"] += r["kite_total"]
            b["model_total"] += r["model_total"]
            b["diff"] += r["model_total"] - r["kite_total"]
            for p in b["parts_diff"]:
                if _num(kite.get(p)) is not None and _num(model.get(p)) is not None:
                    b["parts_diff"][p] += model[p] - kite[p]

    def done(b):
        out = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in b.items() if k != "parts_diff"}
        out["parts_diff"] = {k: round(v, 2) for k, v in b["parts_diff"].items()}
        out["diff_pct"] = round(100.0 * b["diff"] / b["kite_total"], 2) if b["kite_total"] else None
        return out
    return {"days": {d: done(b) for d, b in sorted(days.items())}, "segments": {k: done(b) for k, b in sorted(kinds.items())},
            "accounts": {k: done(b) for k, b in sorted(accounts.items())},   # T-4081: "" = rows with no account recorded
            "all": done(every), "basis": "model - Kite, latest observation of each order; UNMODELLED rows left out of the sums"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-3370: modelled charges vs Kite's charges on recorded real fills.")
    parser.add_argument("--since", default=None, help="first day YYYY-MM-DD (default: everything recorded)")
    parser.add_argument("--db", default=None, help=f"the log file (default: ${ENV} or {FILE} beside the tracker db)")
    parser.add_argument("--json", action="store_true", help="print the summary as JSON")
    args = parser.parse_args(argv)
    out = summary(latest(Path(args.db) if args.db else None, args.since))
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    if not out["days"]:
        print("No Kite charges check recorded yet.")
        return 0
    for name, b in [*out["days"].items(), ("ALL", out["all"])]:
        print(f"{name}: {b['orders']} orders, Kite {_fmt_rupees(b['kite_total'], signed=False)}, model {_fmt_rupees(b['model_total'], signed=False)}, "
              f"model - Kite {_fmt_rupees(b['diff'])} ({b['diff_pct'] if b['diff_pct'] is not None else '-'} %)"
              + (f", {b['unmodelled']} not modelled" if b["unmodelled"] else ""))
    for name, b in out["segments"].items():
        parts = ", ".join(f"{k} {v:+.2f}" for k, v in b["parts_diff"].items() if v)
        print(f"  {name}: {b['orders']} orders, model - Kite {_fmt_rupees(b['diff'])}" + (f" ({parts})" if parts else ""))
    for name, b in out["accounts"].items():   # T-4081: modelled vs Kite per Kite account (only when one is named)
        if name:
            print(f"  account {name}: {b['orders']} orders, model - Kite {_fmt_rupees(b['diff'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
