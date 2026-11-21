"""T-4303: read many rows of the observability store in ONE SQLite step.

Why (measured 21 Nov 2026 on a copy of the live 905 MB store): Python's sqlite3 gives up the interpreter lock around
EVERY row it fetches and must win it back before it hands the row over. In a service whose other threads are busy (the
Ideas service: refresh, probes, status reads), each of those turns waits for the switch interval (5 ms). A summary read of
1,390 rows took 7 ms alone, 3.9 s beside one busy thread and 72 s beside three. The live log read "waiting on a lock"
(7.4 s, 'working 0.0 s') because the time is spent waiting for a turn, not for SQLite. A single aggregate row costs one
turn, so the same read beside three busy threads took 0.24 s.

``packed_rows`` wraps a SELECT in ``json_group_array`` so the store hands back ONE row (the whole result as JSON text),
decoded in one go. Column order and row order are kept. Values come back as JSON values: numbers, text, None.
No trading value; a technical bound only.
"""
from __future__ import annotations

import json
import sqlite3


def packed_rows(conn: sqlite3.Connection, sql: str, args: tuple = (), width: int = 1) -> list[tuple]:
    """The rows of ``sql`` (a SELECT of exactly ``width`` columns, ORDER BY / LIMIT allowed) as tuples, fetched in one step."""
    names = ",".join(f"c{i}" for i in range(width))
    row = conn.execute(f"WITH t({names}) AS ({sql}) SELECT json_group_array(json_array({names})) FROM t", args).fetchone()
    text = row[0] if row else None
    return [tuple(item) for item in json.loads(text)] if text else []
