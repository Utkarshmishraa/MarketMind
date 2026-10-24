"""Read-only export of the server's stored headlines (news.db news_history) for AIAD's one-time copy (T-1257).

The server owns news.db, so the server reads it; AIAD imports the stream into its own news store
(`ai-router news archive-import`, aiad/src/aiad/news/archive.py). Nothing here writes: the connection is opened
read-only (SQLite mode=ro, no WAL checkpoint on close), and the source rows stay untouched until the owner signs off.

Output (stdout, one JSON object per line, ASCII): every row in id order as
  {"id", "item_id", "captured_at", "capture_date", "title", "payload_json"}
then ONE manifest line {"manifest": {"schema", "rows", "per_date", "sha256"}}: the row count, rows per capture_date
and the SHA-256 of all row lines (each line plus "\\n"), so the importer can prove it received the whole stream.

    docker exec marketmind-prod-server python -m src.services.news_history_export
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from collections.abc import Iterator
from typing import TextIO

from src.services.wealth_db import connect_db, db_path

SCHEMA = "mia.news_history.export.v1"
_COLUMNS = ("id", "item_id", "captured_at", "capture_date", "title", "payload_json")


def export_lines(path: str | None = None) -> Iterator[str]:
    """The export as lines (no trailing newline). Raises FileNotFoundError when there is no store (never creates one)."""
    path = path or db_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(f"no server news store at {path}")
    conn = connect_db(path, timeout=10, read_only=True)
    try:
        digest, rows, per_date = hashlib.sha256(), 0, {}
        cursor = conn.execute(f"SELECT {', '.join(_COLUMNS)} FROM news_history ORDER BY id")
        for record in cursor:
            line = json.dumps(dict(zip(_COLUMNS, record)), ensure_ascii=True, sort_keys=True)
            digest.update(line.encode("ascii") + b"\n")
            rows += 1
            per_date[record[3]] = per_date.get(record[3], 0) + 1
            yield line
    finally:
        conn.close()
    yield json.dumps({"manifest": {"schema": SCHEMA, "rows": rows, "per_date": dict(sorted(per_date.items())),
                                   "sha256": digest.hexdigest()}}, ensure_ascii=True, sort_keys=True)


def write_export(out: TextIO, path: str | None = None) -> None:
    for line in export_lines(path):
        out.write(line + "\n")


if __name__ == "__main__":
    write_export(sys.stdout)
    sys.stdout.flush()
