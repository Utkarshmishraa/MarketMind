"""T-567: operational telemetry and decision evidence live in their own SQLite files next to the trading database.

Why (docs/reviews/2026-10/postsession-2026-10-09/B-performance.md, finding 4 / fix 3): orchestrator.sqlite3 (714 MB,
+74 MB/day) also held ~105,000 HTTP-telemetry rows a day (`operational_events`, one commit each) and the append-only
`decision_evidence` (~112 KB per decision, ~80 MB/day, no retention). Every one of those commits took the same
database write lock as the decision, idea, inbox and picks writers.

Layout (same folder as the trading database, names derived from its file name, so the scripts find them too):
    orchestrator.sqlite3                  trading data only
    orchestrator-observability.sqlite3    operational_events, operational_reports, operational_minutes (T-489:
                                          one-minute aggregates, folded in when raw events are pruned; raw events
                                          wait for a verified session bundle, market_observability.archive)
    orchestrator-evidence.sqlite3         decision_evidence (append-only; UPDATE and DELETE blocked by triggers,
                                          except the archive-before-prune retention step; T-489: new payloads are
                                          zlib-compressed BLOBs, see encode_evidence)
Connections go through the shared pool (market_observability.sqlite_pool: WAL, synchronous=NORMAL, busy_timeout),
exactly like Repository.connect().

`migrate_legacy()` moves rows that an older version left in the trading database: copy a chunk into the side file
(INSERT OR IGNORE), re-read and compare every copied row, and only then delete exactly those rows from the trading
database. Chunks are small and each step commits, so a stop at any point is safe and a re-run continues where it
left off (idempotent). Rows that do not match are kept and reported. An emptied legacy table is dropped. The trading
database file does not shrink by itself: VACUUM it in the offline step in docs/OPERATIONS.md (never while services run).

Operator / install use (idempotent, stops nothing):  python -m orchestrator.side_stores migrate --db <orchestrator.sqlite3>
Measure evidence size (read-only):                  python -m orchestrator.side_stores evidence-stats --db <orchestrator.sqlite3>
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from market_observability.ops_minutes import SCHEMA as OPS_MINUTES_SCHEMA
from market_observability.sqlite_pool import pooled_connection

_log = logging.getLogger('orchestrator.side_stores')

OBSERVABILITY, EVIDENCE = 'observability', 'evidence'

OBSERVABILITY_SCHEMA = '''
CREATE TABLE IF NOT EXISTS operational_events (
    event_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL,
    service TEXT NOT NULL, event TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS operational_timestamp ON operational_events(timestamp);
-- T-1026: the batch-health / incident reads ask for a few rare event names, newest first; with only the timestamp
-- index SQLite walked every log row backwards (~18 s live, 18 Oct). (event, timestamp) answers them from the index.
CREATE INDEX IF NOT EXISTS operational_event_time ON operational_events(event, timestamp);
CREATE TABLE IF NOT EXISTS operational_reports (
    captured_at TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS side_store_migrations (
    name TEXT PRIMARY KEY, applied_at TEXT NOT NULL, rows INTEGER NOT NULL, detail TEXT);
''' + ''.join(s + ';\n' for s in OPS_MINUTES_SCHEMA)   # T-489: one-minute aggregates, folded in at prune time

EVIDENCE_NO_DELETE = '''CREATE TRIGGER IF NOT EXISTS decision_evidence_no_delete
    BEFORE DELETE ON decision_evidence
    BEGIN SELECT RAISE(ABORT, 'Decision evidence is immutable'); END;'''

EVIDENCE_SCHEMA = '''
CREATE TABLE IF NOT EXISTS decision_evidence (
    decision_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_decision_evidence_created ON decision_evidence(created_at);
CREATE TRIGGER IF NOT EXISTS decision_evidence_no_update
    BEFORE UPDATE ON decision_evidence
    BEGIN SELECT RAISE(ABORT, 'Decision evidence is immutable'); END;
''' + EVIDENCE_NO_DELETE + '''
CREATE TABLE IF NOT EXISTS side_store_migrations (
    name TEXT PRIMARY KEY, applied_at TEXT NOT NULL, rows INTEGER NOT NULL, detail TEXT);
'''


def side_path(trading_db: 'str | Path', kind: str) -> Path:
    """`<folder>/<stem>-<kind>.sqlite3` next to the trading database (scripts/session_transfer.py uses the same rule)."""
    p = Path(trading_db)
    return p.with_name(f'{p.stem}-{kind}.sqlite3')


class SideStore:
    """A side database with the same connection helper contract as Repository.connect()."""

    def __init__(self, database_path: 'str | Path', schema: str) -> None:
        self.database_path = Path(database_path)
        self.schema = schema
        self._ready = False

    @contextmanager
    def connect(self, busy_ms: int = 30000) -> Iterator[sqlite3.Connection]:
        if not self._ready or not self.database_path.exists():   # first use, or the file was removed (restore, tests)
            self.initialize()
        with pooled_connection(self.database_path, busy_ms=busy_ms, foreign_keys=False) as conn:
            yield conn

    def initialize(self) -> None:
        with pooled_connection(self.database_path, busy_ms=30000, foreign_keys=False) as conn:
            conn.executescript(self.schema)
        self._ready = True


def observability_store(trading_db: 'str | Path') -> SideStore:
    return SideStore(side_path(trading_db, OBSERVABILITY), OBSERVABILITY_SCHEMA)


def evidence_store(trading_db: 'str | Path') -> SideStore:
    return SideStore(side_path(trading_db, EVIDENCE), EVIDENCE_SCHEMA)


@contextmanager
def evidence_prune_connect(store: SideStore) -> Iterator[sqlite3.Connection]:
    """The ONLY path that may delete evidence: archive-before-prune retention (Operations.prune). The no-delete trigger
    is dropped and recreated inside the same IMMEDIATE transaction, so no other writer ever sees it missing."""
    with store.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('DROP TRIGGER IF EXISTS decision_evidence_no_delete')
        yield conn
        conn.execute(EVIDENCE_NO_DELETE)


# ── T-489: decision evidence stored compressed ───────────────────────────────
# A decision's evidence is ~108 KB of JSON, almost all two 300-candle windows (docs/audit/2026-10/W2-P-observability.md).
# New rows store zlib(UTF-8 JSON) as a BLOB in the same payload_json column: no schema change, the same three-column
# INSERT, and each row stays self-contained (no delta chain, so archive-before-prune of any one day never breaks
# another row). Rows written before T-489 stay plain TEXT: they are never rewritten, because rewriting needs an UPDATE
# and decision_evidence_no_update stays in force. The triggers are unchanged. decode_evidence() reads both forms;
# market_observability.archive writes the plain JSON text to the daily archive files, as before.
EVIDENCE_ZLIB_LEVEL = 6


def encode_evidence(text: str) -> bytes:
    return zlib.compress(text.encode('utf-8'), EVIDENCE_ZLIB_LEVEL)


def decode_evidence(value) -> str:
    """payload_json as JSON text: a BLOB is zlib-compressed (T-489), TEXT is a row written before T-489."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return zlib.decompress(bytes(value)).decode('utf-8')
    return value


def evidence_stats(store: SideStore, since: 'str | None' = None) -> dict:
    """Bytes per decision in the hot evidence file, split by encoding (T-489 acceptance: measured before / after)."""
    out = {}
    with store.connect() as conn:
        for kind, count, stored in conn.execute(
                "SELECT typeof(payload_json), COUNT(*), TOTAL(length(CAST(payload_json AS BLOB))) FROM decision_evidence"
                " WHERE created_at >= ? GROUP BY 1", (since or '',)):
            out['zlib' if kind == 'blob' else 'plain'] = {'rows': count, 'stored_bytes': int(stored),
                                                          'bytes_per_decision': round(stored / count) if count else None}
    return out


# ── one-time migration out of the trading database ───────────────────────────
# (table, key column, columns, target kind, rows per chunk). Evidence rows are ~112 KB, so its chunks stay ~5 MB.
LEGACY_TABLES = (
    ('operational_events', 'event_id', ('event_id', 'timestamp', 'service', 'event', 'payload'), OBSERVABILITY, 2000),
    ('operational_reports', 'captured_at', ('captured_at', 'payload'), OBSERVABILITY, 2000),
    ('decision_evidence', 'decision_id', ('decision_id', 'created_at', 'payload_json'), EVIDENCE, 50),
)


def _has_table(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def legacy_pending(trading_connect) -> bool:
    """True while any legacy telemetry/evidence table still exists in the trading database."""
    with trading_connect() as conn:
        return any(_has_table(conn, t[0]) for t in LEGACY_TABLES)


def migrate_legacy(trading_connect, stores: dict, pause_s: float = 0.02, should_stop=lambda: False) -> dict:
    """Move legacy rows from the trading database into the side stores. Idempotent; never deletes a row that is not
    proven identical in the side store. `stores` = {'observability': SideStore, 'evidence': SideStore}."""
    started = time.monotonic()
    report: dict = {'tables': {}, 'errors': []}
    for table, key, cols, kind, chunk in LEGACY_TABLES:
        store = stores[kind]
        with trading_connect() as conn:
            if not _has_table(conn, table):
                report['tables'][table] = {'status': 'absent', 'moved': 0}
                continue
            total = conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        moved, status = 0, 'moved'
        col_list, marks = ','.join(cols), ','.join('?' * len(cols))
        while True:
            if should_stop():
                status = 'interrupted'
                break
            with trading_connect() as conn:
                rows = [tuple(r) for r in conn.execute(
                    f'SELECT {col_list} FROM {table} ORDER BY rowid LIMIT ?', (chunk,)).fetchall()]
            if not rows:
                break
            keys = [r[0] for r in rows]
            with store.connect() as dst:
                dst.executemany(f'INSERT OR IGNORE INTO {table} ({col_list}) VALUES ({marks})', rows)
            with store.connect() as dst:
                found = {tuple(r)[0]: tuple(r) for r in dst.execute(
                    f'SELECT {col_list} FROM {table} WHERE {key} IN ({",".join("?" * len(keys))})', keys)}
            same = [r[0] for r in rows if found.get(r[0]) == r]
            if len(same) != len(rows):
                bad = [k for k in keys if k not in set(same)]
                report['errors'].append(f'{table}: {len(bad)} row(s) differ from the side store copy and were kept '
                                        f'in the trading database (first key {bad[0]!r})')
                status = 'mismatch'
            if same:
                with trading_connect() as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    # legacy immutability triggers (decision_evidence): the verified rows now live in the side store
                    for (trigger,) in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?",
                                                   (table,)).fetchall():
                        conn.execute(f'DROP TRIGGER IF EXISTS "{trigger}"')
                    conn.execute(f'DELETE FROM {table} WHERE {key} IN ({",".join("?" * len(same))})', same)
                moved += len(same)
            if status == 'mismatch':
                break
            if pause_s:
                time.sleep(pause_s)   # let the trading writers in between chunks
        if status == 'moved':
            with trading_connect() as conn:
                left = conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                if left == 0:
                    conn.execute(f'DROP TABLE IF EXISTS {table}')    # triggers and indexes go with it
                    status = 'done'
        with store.connect() as dst:
            dst.execute('INSERT OR REPLACE INTO side_store_migrations VALUES (?,?,?,?)',
                        (f'legacy:{table}', datetime.now(timezone.utc).isoformat(), moved,
                         json.dumps({'status': status, 'legacy_rows_at_start': total})))
        report['tables'][table] = {'status': status, 'moved': moved, 'legacy_rows_at_start': total}
    report['seconds'] = round(time.monotonic() - started, 1)
    report['complete'] = not report['errors'] and all(
        t['status'] in ('absent', 'done') for t in report['tables'].values())
    level = logging.WARNING if report['errors'] else logging.INFO
    _log.log(level, 'side_store_migration', extra={'athena_event': 'side_store_migration', 'athena_fields': {
        'complete': report['complete'], 'seconds': report['seconds'], 'errors': report['errors'][:5],
        **{f'{t}_moved': v['moved'] for t, v in report['tables'].items()},
        **{f'{t}_status': v['status'] for t, v in report['tables'].items()}}})
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m orchestrator.side_stores', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('migrate', help='move legacy telemetry/evidence rows out of the trading database (idempotent)')
    m.add_argument('--db', required=True, help='path of orchestrator.sqlite3')
    s = sub.add_parser('evidence-stats', help='bytes per decision in the evidence file, plain vs zlib (T-489)')
    s.add_argument('--db', required=True, help='path of orchestrator.sqlite3')
    s.add_argument('--since', help='only rows created at or after this ISO timestamp')
    args = ap.parse_args(argv)
    db = Path(args.db)
    if not db.is_file():
        print(f'{db} not found')
        return 2
    if args.cmd == 'evidence-stats':
        print(json.dumps(evidence_stats(evidence_store(db), args.since), indent=2))
        return 0

    @contextmanager
    def trading_connect():
        with pooled_connection(db, busy_ms=30000, foreign_keys=True) as conn:
            yield conn
    report = migrate_legacy(trading_connect, {OBSERVABILITY: observability_store(db), EVIDENCE: evidence_store(db)})
    print(json.dumps(report, indent=2))
    return 0 if report['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
