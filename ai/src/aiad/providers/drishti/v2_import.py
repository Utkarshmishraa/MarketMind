"""Credit continuity from the v2 POC (T-4117, owner 19 Nov 2026 night: v2 is removed after tonight).

The first phase (at most 300 of the 1,000 grant, reserve 700) must count what v2 already spent: 178 credits by v2's
estimate, 171 real (Drishti's balance read 829 at 02:25 IST, 19 Nov 2026). This one-time import copies v2's Drishti
database (v2 `var/db/drishti.sqlite3`, kept as DEFAULT_SOURCE: credit_ledger, credit_reservations, answers) into ours, so
spent, the daily cap and the reserve stay correct and an answer already paid for is never paid again.

Idempotent: every copied row is marked in `v2_imports` (table, v2 row key), so a second run adds nothing. The source
is opened read-only. Ledger rows keep their times (restamped in our one text form), ids are new (ours only grow) and
the v2 id is written into the row's ticket. Answer bodies are redacted again (secret-named fields hidden); request
params never held a secret (checked: 0 of 64) and are filtered again anyway.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from aiad.providers.drishti import store
from aiad.providers.drishti.client import redact

# The copy kept after v2's removal (an SQLite backup of v2's var/db/drishti.sqlite3, 19 Nov 2026 night; local-data is
# gitignored); pass another path as the first argument.
DEFAULT_SOURCE = Path(r"D:\MarketMind\local-data\drishti\v2-drishti.sqlite3")
MARKS = """CREATE TABLE IF NOT EXISTS v2_imports (tbl TEXT NOT NULL, ref TEXT NOT NULL, imported_at TEXT NOT NULL,
    PRIMARY KEY (tbl, ref));"""
log = logging.getLogger(__name__)


def _stamp(text: str | None) -> str | None:
    if not text:
        return text
    return store.utc(datetime.fromisoformat(str(text).replace("Z", "+00:00")))


def _mark(con: sqlite3.Connection, table: str, ref: str, now: str) -> bool:
    """True when (table, ref) was not imported before (and is marked now)."""
    return con.execute("INSERT OR IGNORE INTO v2_imports VALUES (?, ?, ?)", (table, ref, now)).rowcount == 1


def run(source: Path = DEFAULT_SOURCE, target: Path | None = None, *, now: datetime | None = None) -> dict:
    """Copy v2's ledger, reservations and answer cache into ours once; returns the counts and our spent total."""
    src = sqlite3.connect(f"file:{Path(source).as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    con = store.connect(target)
    con.executescript(MARKS)
    at = store.utc(now or datetime.now().astimezone())
    counts = {"credit_ledger": 0, "credit_reservations": 0, "answers": 0}
    try:
        con.execute("BEGIN IMMEDIATE")
        try:
            for r in src.execute("SELECT * FROM credit_ledger ORDER BY id"):
                if not _mark(con, "credit_ledger", str(r["id"]), at):
                    continue
                params = json.loads(r["params"] or "{}")
                con.execute(
                    "INSERT INTO credit_ledger (at_utc, at_ist, endpoint, purpose, module, request_id, params,"
                    " http_status, estimated_credits, actual_credits, balance_before, balance_after, ticket, duration_ms,"
                    " error, from_cache, provider_request_id, outcome) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (_stamp(r["at_utc"]), r["at_ist"], r["endpoint"], r["purpose"], f"v2:{r['module']}", r["request_id"],
                     json.dumps(store.safe_params(params), sort_keys=True), r["http_status"], r["estimated_credits"],
                     r["actual_credits"], r["balance_before"], r["balance_after"], f"v2 {r['ticket']} (row {r['id']})",
                     r["duration_ms"], r["error"], r["from_cache"] or 0, r["provider_request_id"], r["outcome"]))
                counts["credit_ledger"] += 1
            for r in src.execute("SELECT * FROM credit_reservations"):
                if not _mark(con, "credit_reservations", r["request_id"], at):
                    continue
                params = store.safe_params(json.loads(r["params"] or "{}"))
                con.execute("INSERT OR IGNORE INTO credit_reservations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (r["request_id"], f"v2:{r['run_id']}", r["endpoint"], json.dumps(params, sort_keys=True),
                             r["estimated_credits"], r["status"], _stamp(r["reserved_at"]), _stamp(r["sent_at"]),
                             _stamp(r["closed_at"]), r["actual_credits"], r["provider_request_id"], r["note"]))
                counts["credit_reservations"] += 1
            for r in src.execute("SELECT * FROM answers"):
                if not _mark(con, "answers", r["key"], at):
                    continue
                body = json.dumps(redact(json.loads(r["body"])))
                con.execute("INSERT OR IGNORE INTO answers VALUES (?,?,?,?,?)",
                            (r["key"], r["endpoint"], r["params"], _stamp(r["fetched_at"]), body))
                counts["answers"] += 1
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        spent = store.spent_total(con)
        real = con.execute("SELECT COALESCE(SUM(actual_credits), 0) FROM credit_ledger WHERE purpose = 'reconcile'"
                           " AND module LIKE 'v2:%'").fetchone()[0]
    finally:
        src.close()
        con.close()
    log.info("drishti_v2_import ledger=%s reservations=%s answers=%s spent_by_our_ledger=%g v2_real=%g",
             counts["credit_ledger"], counts["credit_reservations"], counts["answers"], spent, real)
    return {"imported": counts, "spent_estimated": spent, "v2_real": float(real)}


def main(argv: list[str] | None = None) -> int:
    """`python -m aiad.providers.drishti.v2_import [v2 drishti.sqlite3]`: the one-time copy (safe to run again)."""
    args = sys.argv[1:] if argv is None else argv
    source = Path(args[0]) if args else DEFAULT_SOURCE
    if not source.is_file():
        print(f"no v2 Drishti database at {source}")
        return 2
    print(json.dumps(run(source)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
