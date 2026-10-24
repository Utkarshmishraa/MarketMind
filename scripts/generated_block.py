"""One helper for the generated tables inside hand-written docs (owners_table.py, batches_table.py): a block between a
BEGIN and an END marker line is produced from its source file and never edited by hand."""
from __future__ import annotations

from pathlib import Path


def current(doc: str, begin: str, end: str, name: str) -> str:
    """The block (markers included) as it stands in ``doc``; SystemExit when the markers are missing."""
    start, stop = doc.find(begin), doc.find(end)
    if start < 0 or stop < start:
        raise SystemExit(f"{name}: the generated-table markers are missing")
    return doc[start:stop + len(end)]


def run(path: Path, wanted: str, begin: str, end: str, *, check: bool, hint: str) -> int:
    """--check: 1 when the block in ``path`` differs from ``wanted``; else rewrite it (LF)."""
    doc = path.read_text(encoding="utf-8")
    found = current(doc, begin, end, path.name)
    if check:
        if found != wanted:
            print(f"{path.name}: the generated table differs from its source: run {hint}")
            return 1
        return 0
    path.write_text(doc.replace(found, wanted), encoding="utf-8", newline="\n")
    return 0
