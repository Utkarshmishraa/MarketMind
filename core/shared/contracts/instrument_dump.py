"""The daily Kite instrument-list dump the Insight data service keeps (T-1453): where a day's list is and how to read it.

The Insight data service writes ``instruments-<EXCHANGE>-<YYYY-MM-DD>.csv`` as Kite sends it (plain CSV) and compresses
every older complete day to ``.csv.gz`` when the next day's list arrives (``market_data.instrument_master.
compress_old_dumps``). A reader of a day's list therefore finds the plain file on that same evening and the compressed
one later; the content decides how it is opened (gzip magic bytes), never the file name.
"""
from __future__ import annotations

import gzip
import os
from datetime import date
from pathlib import Path

GZIP_MAGIC = b"\x1f\x8b"
# Where the after-close jobs find the Insight data service's cache (the dumps above), mounted read-only for them.
INSIGHT_STATE_DIR = Path(os.getenv("MIA_INSIGHT_STATE_DIR") or "/var/lib/mia/insight-data")


def day_dump(cache_dir: Path | str, exchange: str, day: date | str) -> Path | None:
    """The complete instrument list of one day, plain or compressed; None when there is none. The ``-early`` copy (a
    list fetched before Kite's daily publication, maybe incomplete) is never returned."""
    stem = f"instruments-{exchange}-{day.isoformat() if isinstance(day, date) else day}"
    for name in (f"{stem}.csv", f"{stem}.csv.gz"):
        path = Path(cache_dir) / name
        if path.is_file():
            return path
    return None


def open_dump(path: Path | str):
    """A text handle on an instrument list: gzip when the file starts with the gzip magic bytes, else plain CSV."""
    with open(path, "rb") as raw:
        head = raw.read(2)
    if head == GZIP_MAGIC:
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return open(path, "r", encoding="utf-8", newline="")
