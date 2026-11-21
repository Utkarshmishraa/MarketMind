"""T-489: one-minute aggregates of the Operations events, folded in when raw events are pruned.

Raw `operational_events` stay in the observability store for retention.operations_events_days (7, T-2972). When a day is
pruned (archive-before-prune, shared.observability.archive), its rows are first folded into `operational_minutes`
INSIDE THE SAME TRANSACTION as their DELETE (archive_table_days(before_delete=fold_rows)). So every raw row is counted
exactly once, at the moment it leaves the hot store: a crash rolls back both the fold and the delete, a late arrival
for an already pruned day is added to that day's minutes when it is pruned in turn, and nothing is ever recomputed
from a partial day.

    operational_minutes   minute 'YYYY-MM-DDTHH:MM' (UTC, the event timestamp's first 16 characters), service, event,
                          events, server_errors (data.status >= 500 without data.unavailable: an answer the
                          service tagged as an expected state, e.g. market-data while Kite is logged out, is not a
                          server fault; counts_as_server_error), client_errors (400-499),
                          duration_n / duration_sum_ms / duration_max_ms (data.duration_ms of non-streaming events;
                          the same filter as Operations.summary)

minute_stats() answers any range from both sides (folded minutes + the raw rows still present), so a total does not
change when a day is pruned. Percentiles cannot be rebuilt from these sums; they stay a raw-window (last 7 days, T-2972)
figure and in the verified daily ops-events archive files. Pure standard library.
"""
from __future__ import annotations

import sqlite3

from shared.observability.packed_read import packed_rows

SCHEMA = (
    'CREATE TABLE IF NOT EXISTS operational_minutes ('
    ' minute TEXT NOT NULL, service TEXT NOT NULL, event TEXT NOT NULL,'
    ' events INTEGER NOT NULL, server_errors INTEGER NOT NULL, client_errors INTEGER NOT NULL,'
    ' duration_n INTEGER NOT NULL, duration_sum_ms REAL NOT NULL, duration_max_ms REAL,'
    ' PRIMARY KEY (minute, service, event)) WITHOUT ROWID',
)

# Operations service id -> its per-service p95 budget key in core/config/ui/perf-budget.json apiP95Ms (the service names
# in deploy/docker/services.json). Read by ideas/budget_report.py and shared/observability/page_timing.py.
BUDGET_SERVICES = {"ORCHESTRATOR": "ideas", "INSIGHT_DATA": "market-data", "TRACKER": "trades", "SERVER": "broker"}

_NUM = "IN ('integer','real')"
# One row per (minute, service, event) of the operational_events rows chosen by {where}. Invalid JSON payloads still
# count as events (no status, no duration) instead of failing the fold.
_GROUP = f'''
SELECT minute, service, event, COUNT(*) AS events,
       TOTAL(typeof(status) {_NUM} AND status >= 500 AND unavailable IS NULL) AS server_errors,
       TOTAL(typeof(status) {_NUM} AND status >= 400 AND status < 500) AS client_errors,
       TOTAL(typeof(duration) {_NUM} AND streaming = 0) AS duration_n,
       TOTAL(CASE WHEN typeof(duration) {_NUM} AND streaming = 0 THEN duration END) AS duration_sum_ms,
       MAX(CASE WHEN typeof(duration) {_NUM} AND streaming = 0 THEN duration END) AS duration_max_ms
FROM (
    SELECT substr(timestamp, 1, 16) AS minute, service, event,
           CASE WHEN json_valid(payload) THEN json_extract(payload, '$.data.status') END AS status,
           CASE WHEN json_valid(payload) THEN json_extract(payload, '$.data.duration_ms') END AS duration,
           CASE WHEN json_valid(payload) THEN json_extract(payload, '$.data.unavailable') END AS unavailable,
           CASE WHEN json_valid(payload) THEN COALESCE(json_extract(payload, '$.data.streaming'), 0) ELSE 0 END
               AS streaming
    FROM operational_events WHERE {{where}})
WHERE true GROUP BY minute, service, event'''

_COLUMNS = ('minute', 'service', 'event', 'events', 'server_errors', 'client_errors', 'duration_n',
            'duration_sum_ms', 'duration_max_ms')


def counts_as_server_error(status, unavailable=None) -> bool:
    """The one reading of a 5xx for the Operations figures: status >= 500, unless the service tagged the answer as an
    expected unavailable state (data.unavailable, shared.observability.client UNAVAILABLE_HEADER_BYTES)."""
    return isinstance(status, (int, float)) and not isinstance(status, bool) and status >= 500 and not unavailable


def request_weight(sampled) -> float:
    """How many requests one recorded http_request row stands for. Fast successful GETs are recorded at
    logging.request_success_get_sample (data.sampled, e.g. 0.25) while every error is kept, so an unweighted count
    overstates the 5xx rate (live 24 Oct, market-data: 68.7 % recorded vs 39.0 % of the requests)."""
    try:
        rate = float(sampled)
    except (TypeError, ValueError):
        return 1.0
    return 1.0 / rate if 0 < rate < 1 else 1.0


def ensure_schema(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA:          # execute(), never executescript(): that would commit the caller's transaction
        conn.execute(statement)


def fold_rows(conn: sqlite3.Connection, keys: list[str]) -> int:
    """Add the operational_events rows with these event_ids to operational_minutes. Called by archive_table_days on
    the delete connection, in the same transaction and just before the DELETE of exactly these keys."""
    if not keys:
        return 0
    ensure_schema(conn)
    where = f'event_id IN ({",".join("?" * len(keys))})'
    cur = conn.execute(
        'INSERT INTO operational_minutes (' + ','.join(_COLUMNS) + ') ' + _GROUP.format(where=where) +
        ' ON CONFLICT(minute, service, event) DO UPDATE SET'
        ' events = events + excluded.events,'
        ' server_errors = server_errors + excluded.server_errors,'
        ' client_errors = client_errors + excluded.client_errors,'
        ' duration_n = duration_n + excluded.duration_n,'
        ' duration_sum_ms = duration_sum_ms + excluded.duration_sum_ms,'
        ' duration_max_ms = COALESCE(max(duration_max_ms, excluded.duration_max_ms),'
        '                            duration_max_ms, excluded.duration_max_ms)', keys)
    return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0


def minute_stats(conn: sqlite3.Connection, lo: str, hi: str) -> list[dict]:
    """Per-minute figures for lo <= minute < hi ('YYYY-MM-DDTHH:MM' UTC): folded minutes plus the raw rows still in
    operational_events, merged. Sorted by minute, service, event."""
    ensure_schema(conn)
    raw = _GROUP.format(where='timestamp >= ? AND timestamp < ?')
    rows = packed_rows(conn,
        'SELECT minute, service, event, SUM(events), SUM(server_errors), SUM(client_errors), SUM(duration_n),'
        ' TOTAL(duration_sum_ms), MAX(duration_max_ms) FROM ('
        ' SELECT ' + ','.join(_COLUMNS) + ' FROM operational_minutes WHERE minute >= ? AND minute < ?'
        ' UNION ALL ' + raw + ') GROUP BY minute, service, event ORDER BY minute, service, event',
        (lo, hi, lo, hi), 9)   # T-4303: one step, not one interpreter turn per minute row
    return [{'minute': r[0], 'service': r[1], 'event': r[2], 'events': int(r[3]), 'server_errors': int(r[4]),
             'client_errors': int(r[5]), 'duration_n': int(r[6]), 'duration_sum_ms': float(r[7]),
             'duration_max_ms': r[8]} for r in rows]
