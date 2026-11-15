"""T-1453 follow-up: the nightly Kite archive takes the day's instrument list whether it is plain CSV (the same evening:
the Insight data service compresses a day only when the next day's list arrives) or gzip, judged by its content, and
always stores it as a real gzip file with the right row count; a plain file never crashes it."""
from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from backtest.tools import kite_archive

DAY = "2026-10-23"
LISTING = b"instrument_token,tradingsymbol\n1,NIFTY26O2723000CE\n2,NIFTY26O2723000PE\n3,NIFTY26OCTFUT\n"
CASES = [(f"instruments-NFO-{DAY}.csv", False), (f"instruments-NFO-{DAY}.csv.gz", True),
         (f"instruments-NFO-{DAY}.csv.gz", False), (f"instruments-NFO-{DAY}.csv", True)]


@pytest.mark.parametrize("name,compressed", CASES, ids=["plain", "gzip", "plain-named-gz", "gzip-named-csv"])
def test_the_days_instrument_list_is_archived_plain_or_gzip(tmp_path, monkeypatch, name, compressed):
    insight = tmp_path / "insight"
    insight.mkdir()
    (insight / name).write_bytes(gzip.compress(LISTING) if compressed else LISTING)
    (insight / f"instruments-NFO-{DAY}-early.csv").write_bytes(b"instrument_token\n9\n")   # never the early copy
    monkeypatch.setattr(kite_archive, "INSIGHT", insight)
    monkeypatch.setattr(kite_archive, "DATA", tmp_path / "data")
    monkeypatch.setattr(kite_archive, "CHAIN_ARCHIVE", tmp_path / "chain")   # T-3023: no chain archive here
    monkeypatch.setenv("TRADE_TRACKER_URL", "")                            # nor a trades service
    data = kite_archive.collect(DAY)
    assert data["instruments_NFO"] == insight / name
    manifest = kite_archive.write_day(DAY, tmp_path / "box", data={"instruments_NFO": data["instruments_NFO"]})
    entry = next(f for f in manifest["files"] if f["dataset"] == "instruments_NFO")
    assert entry["rows"] == 3 and entry["file"] == "instruments_NFO.csv.gz"
    stored = Path(tmp_path / "box" / f"date={DAY}" / entry["file"])
    assert gzip.decompress(stored.read_bytes()) == LISTING                 # a real gzip file, content unchanged
