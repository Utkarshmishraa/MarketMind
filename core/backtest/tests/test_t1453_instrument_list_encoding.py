"""T-1453: the index option-chain archive (session_options) reads the day's Kite instrument list whether it is plain
CSV (Kite sends it uncompressed; the current day's dump stays plain until the next day's fetch compresses it) or gzip,
judged by the file's content (magic bytes), never by its name."""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
from datetime import date

import pytest

from backtest.tools import fetch_session_options as tool

SESSION = date(2026, 10, 16)


def _listing_text() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["instrument_token", "tradingsymbol", "name", "expiry", "strike", "instrument_type"])
    token = 1
    for strike in range(22000, 24050, 50):
        for kind in ("CE", "PE"):
            w.writerow([token, f"NIFTY26O20{strike}{kind}", "NIFTY", "2026-10-20", strike, kind])
            token += 1
    return buf.getvalue()


def _snapshots(folder):
    """T-3023: the day's chain snapshots as market-data's nightly archive holds them (gzip JSON lines + manifest)."""
    day = folder / "archive" / SESSION.isoformat()
    day.mkdir(parents=True)
    path = day / "chain_snapshots.jsonl.gz"
    path.write_bytes(gzip.compress(json.dumps({"snapshot_id": 1, "captured_at": "2026-10-16T15:39:00+05:30",
                                               "symbol": "NIFTY", "expiry": "2026-10-20", "atm": 23150}).encode() + b"\n"))
    info = {"file": path.name, "rows": 1, "bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (day / "manifest.json").write_text(json.dumps({"files": {"chain_snapshots": info}}), encoding="utf-8")
    return folder / "archive"


# (file name, gzip content?): the same evening's plain dump, an older compressed one, and both mislabelled cases
CASES = [("instruments-NFO-2026-10-16.csv", False), ("instruments-NFO-2026-10-16.csv.gz", True),
         ("instruments-NFO-2026-10-16.csv.gz", False), ("instruments-NFO-2026-10-16.csv", True)]


@pytest.mark.parametrize("name,compressed", CASES, ids=["plain", "gzip", "plain-named-gz", "gzip-named-csv"])
def test_the_index_chain_is_read_from_a_plain_or_a_gzip_instrument_list(tmp_path, name, compressed):
    archive = _snapshots(tmp_path)
    data = _listing_text().encode("utf-8")
    (tmp_path / name).write_bytes(gzip.compress(data) if compressed else data)
    found = tool.index_chain_contracts(SESSION, tmp_path, width=10, archive=archive)
    assert len(found) == 42                                         # 21 strikes x CE / PE around the 23150 ATM
    assert {c["source"] for c in found.values()} == {"INDEX_CHAIN"}


def test_the_dump_lookup_prefers_the_complete_list_and_never_the_early_copy(tmp_path):
    from shared.contracts.instrument_dump import day_dump, open_dump
    (tmp_path / "instruments-NFO-2026-10-16-early.csv").write_text("x", encoding="utf-8")
    assert day_dump(tmp_path, "NFO", SESSION) is None               # an early (maybe incomplete) list is not used
    (tmp_path / "instruments-NFO-2026-10-16.csv.gz").write_bytes(gzip.compress(b"a\n1\n"))
    assert day_dump(tmp_path, "NFO", "2026-10-16").name.endswith(".csv.gz")
    (tmp_path / "instruments-NFO-2026-10-16.csv").write_text("a\n2\n", encoding="utf-8")
    plain = day_dump(tmp_path, "NFO", SESSION)
    assert plain.name.endswith(".csv")
    with open_dump(plain) as handle:
        assert handle.read() == "a\n2\n"
