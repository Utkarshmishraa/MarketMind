"""Read many SQLite rows in ONE sqlite3 step (T-2300 / T-2195 / T-2274 / T-2623).

Why: CPython's sqlite3 releases the GIL around every ``sqlite3_step``, i.e. once per row, and must take it back before
the next row. While another thread of the ideas process runs Python code (monitor and list builds, the decision
cycle), each take-back waits up to the switch interval (5 ms), so a read costs about (rows x a few ms) whatever its SQL.
Measured on the 4 Nov after-close copy (Python 3.11, WSL) with ONE CPU-bound thread running beside it: inbox.items(100)
2 ms alone -> 212-361 ms, inbox.counts 1 -> 80 ms, a 700-row status read 1 -> 450-765 ms, the ideas list read
35 -> 2,700-3,800 ms; the same 100 inbox rows aggregated into one row took 6-16 ms. Live in session (3-4 Nov
http_request steps_ms) the list's ``rows`` step took 470-980 ms and the tiny ``counts`` / ``inbox`` / ``links`` steps up
to 480 ms: the time follows the number of rows, not the bytes.

So a read that returns many rows asks SQLite for ONE row holding a JSON array of them (json_group_array), decoded
by one json.loads (no GIL hand-off per row). The order is carried by an explicit ROW_NUMBER over the read's own ORDER BY
(an aggregate's input order is not guaranteed by SQLite), and REAL values travel as printf('%!.17g') text, since
SQLite's JSON writes 15 significant digits (0.1 + 0.2 came back as 0.3); 17 digits round-trip on the Linux images
(x86-64 long double, and SQLite 3.43+ everywhere; checked by the tests). Table and column metadata comes from
``SchemaCache`` (one ``PRAGMA schema_version`` step instead of a table_info / sqlite_master scan per read).
"""
from __future__ import annotations

import json
import sqlite3
from typing import Iterable, Sequence


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def rows_at_once(conn: sqlite3.Connection, table: str, columns: Sequence[str], *, where: str = "",
                 order: str, params: Iterable = (), tail: str = "", tail_params: Iterable = ()) -> list[dict]:
    """The rows of ``SELECT <columns> FROM <table> [WHERE where] ORDER BY order [tail]`` as dicts, in that order, from
    ONE sqlite3 step. ``tail`` is ``LIMIT ? OFFSET ?`` style text (its values in ``tail_params``). ``order`` must be a
    total order (end it with a unique column). Text, integers and NULL come back as they are stored; a REAL value
    travels as ["<printf %!.17g>"] (a JSON array no stored text can produce) and is read back with float()."""
    columns = list(columns)
    values = ", ".join(f"CASE WHEN typeof({_quote(c)}) = 'real' THEN json_array(printf('%!.17g', {_quote(c)}))"
                       f" ELSE {_quote(c)} END" for c in columns)
    filtered = f" WHERE {where}" if where else ""
    # the window's ORDER BY is the read's own, so SQLite walks the same index once for both (no extra sort; the T-2125
    # index plans are unchanged) and the LIMIT still stops the walk early
    sql = (f"SELECT json_group_array(json_array(_n, {values})) FROM (SELECT ROW_NUMBER() OVER (ORDER BY {order}) AS _n,"
           f" * FROM {table}{filtered} ORDER BY {order}{' ' + tail if tail else ''})")
    text = conn.execute(sql, (*params, *tail_params)).fetchone()[0]
    out = []
    for row in sorted(json.loads(text), key=lambda r: r[0]):
        out.append({name: float(value[0]) if isinstance(value, list) else value
                    for name, value in zip(columns, row[1:])})
    return out


class SchemaCache:
    """Tables and columns of ONE database, re-read only when its ``PRAGMA schema_version`` moves (every CREATE /
    ALTER / migration moves it). One per store object; safe across threads (a stale read only re-reads)."""

    def __init__(self) -> None:
        self._version: int | None = None
        self._tables: frozenset[str] = frozenset()
        self._columns: dict[str, tuple[tuple[str, str], ...]] = {}

    def _sync(self, conn: sqlite3.Connection) -> None:
        version = conn.execute("PRAGMA schema_version").fetchone()[0]
        if version != self._version:
            text = conn.execute("SELECT json_group_array(name) FROM sqlite_master WHERE type='table'").fetchone()[0]
            self._tables, self._columns, self._version = frozenset(json.loads(text)), {}, version

    def tables(self, conn: sqlite3.Connection) -> frozenset[str]:
        self._sync(conn)
        return self._tables

    def columns(self, conn: sqlite3.Connection, table: str) -> tuple[tuple[str, str], ...]:
        """(name, declared type) of ``table`` in table order; () when the table does not exist."""
        self._sync(conn)
        found = self._columns.get(table)
        if found is None:
            text = conn.execute("SELECT json_group_array(json_array(name, type)) FROM pragma_table_info(?)",
                                (table,)).fetchone()[0]
            found = self._columns[table] = tuple((name, kind) for name, kind in json.loads(text))
        return found

    def names(self, conn: sqlite3.Connection, table: str) -> list[str]:
        return [name for name, _kind in self.columns(conn, table)]
