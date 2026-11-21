"""T-4303: read many rows of a SQLite store in ONE SQLite step.

Why (measured 21 Nov 2026 on a copy of the live 905 MB store): Python's sqlite3 gives up the interpreter lock around
EVERY row it fetches and must win it back before it hands the row over. In a service whose other threads are busy (the
Ideas service: refresh, probes, status reads), each of those turns waits for the switch interval (5 ms). A summary read of
1,390 rows took 7 ms alone, 3.9 s beside one busy thread and 72 s beside three. The live log read "waiting on a lock"
(7.4 s, 'working 0.0 s') because the time is spent waiting for a turn, not for SQLite. A single aggregate row costs one
turn, so the same read beside three busy threads took 0.24 s.

``packed_rows`` wraps a SELECT so the store hands back ONE row (the whole result as one JSON text built cell by cell),
decoded in one go; ``packed_dicts`` is the same with the column names. Column order and row order are kept. Values come
back as Python would fetch them: int, float, str, None. Floats are written with ``quote()``, which keeps all 17 digits
(``json_array`` rounds to 15, so 0.1+0.2 came back as 0.3). A BLOB cell (JSON cannot hold one) or a value the decoder
refuses makes the read fall back to the plain row-by-row fetch, so the answer is always the plain read's answer.
No trading value; a technical bound only.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys

_NAMES: dict[str, tuple[str, ...]] = {}
_NAMES_MAX = 512


def _cell(i: int) -> str:
    """The JSON text of column ``c<i>`` of the wrapped result: integers as they are, floats lossless (quote), text quoted.
    ``|| ''`` drops a JSON subtype (a json_extract object) so text stays a string; a BLOB raises (json_quote refuses it)."""
    c = f"c{i}"
    return (f"CASE typeof({c}) WHEN 'integer' THEN CAST({c} AS TEXT) WHEN 'real' THEN quote({c}) "
            f"WHEN 'text' THEN json_quote({c} || '') WHEN 'null' THEN 'null' ELSE json_quote({c}) END")


def _plain(conn: sqlite3.Connection, sql: str, args: tuple) -> list[tuple]:
    return [tuple(row) for row in conn.execute(sql, args).fetchall()]


def packed_rows(conn: sqlite3.Connection, sql: str, args: tuple = (), width: int = 1) -> list[tuple]:
    """The rows of ``sql`` (a SELECT of exactly ``width`` columns, ORDER BY / LIMIT allowed) as tuples, fetched in one step."""
    names = ",".join(f"c{i}" for i in range(width))
    cells = " || ',' || ".join(_cell(i) for i in range(width))
    packed = f"WITH _packed({names}) AS ({sql}) SELECT '[' || COALESCE(group_concat('[' || {cells} || ']', ','), '') || ']' FROM _packed"
    try:
        row = conn.execute(packed, args).fetchone()
        return [tuple(item) for item in json.loads(row[0])] if row and row[0] else []
    except (sqlite3.OperationalError, ValueError) as exc:
        if isinstance(exc, sqlite3.OperationalError) and not any(word in str(exc).upper() for word in ("BLOB", "TOO BIG")):
            raise                                   # a real SQL error (no such table, locked) is the caller's, as before
        return _plain(conn, sql, args)              # a BLOB cell, a number JSON cannot carry, or a result past SQLite's
                                                    # one-string limit: the plain read's answer


def _names(conn: sqlite3.Connection, sql: str, args) -> tuple[str, ...]:
    names = _NAMES.get(sql)
    if names is None:
        names = tuple(d[0] for d in conn.execute(f"SELECT * FROM ({sql}) LIMIT 0", args).description)
        if len(_NAMES) >= _NAMES_MAX:
            _NAMES.clear()
        _NAMES[sql] = names
    return names


def packed_dicts(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    """The rows of ``sql`` as dicts keyed by the statement's column names (aliases kept), fetched in one step."""
    names = _names(conn, sql, args)
    return [dict(zip(names, row)) for row in packed_rows(conn, sql, args, len(names))]


def packed_tuples(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[tuple]:
    """The rows of ``sql`` as tuples (any number of columns, counted from the statement), fetched in one step."""
    return packed_rows(conn, sql, args, len(_names(conn, sql, args)))


SWITCH_INTERVAL_ENV = "IDEAS_SWITCH_INTERVAL_SECONDS"
SWITCH_INTERVAL_DEFAULT_S = 0.001


def short_switch_interval(environ=None) -> float:
    """T-3589 / T-4199: how long a thread may hold the interpreter before another is offered it, set for THIS process (the Ideas
    service). Python's 5 ms default makes every sqlite3 row, which gives the lock up and must win it back, wait up to 5 ms beside
    a busy thread. Measured on copies of the live stores (Linux, one busy thread): the monitor build 2.1 s at 5 ms, 0.46 s at
    1 ms, 0.3 s at 0.5 ms; a 2,975-row read 4.1 s, 0.72 s, 0.56 s. packed_rows removes the rows that matter most; this bounds the
    rest (statements that still fetch a few rows each). Unset or unreadable: 1 ms; the environment variable overrides.
    A technical bound, no trading value."""
    env = os.environ if environ is None else environ
    try:
        seconds = float(env.get(SWITCH_INTERVAL_ENV, "") or SWITCH_INTERVAL_DEFAULT_S)
    except ValueError:
        seconds = SWITCH_INTERVAL_DEFAULT_S
    if not 0.0001 <= seconds <= 0.05:
        seconds = SWITCH_INTERVAL_DEFAULT_S
    sys.setswitchinterval(seconds)
    return seconds
