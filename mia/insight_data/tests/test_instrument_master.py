"""DF-1: versioned instrument master. Synthetic instrument rows only (no Kite call)."""
from __future__ import annotations

import asyncio
import gzip
from datetime import date, datetime, timedelta, timezone

from insight_data.instrument_master import InstrumentMaster, compress_old_dumps
from insight_data.kite import KiteClient

IST = timezone(timedelta(hours=5, minutes=30))


def row(token, symbol, expiry="2026-10-27", strike="22600", lot="65", typ="CE"):
    return {"instrument_token": str(token), "tradingsymbol": symbol, "name": "NIFTY", "expiry": expiry,
            "strike": strike, "instrument_type": typ, "segment": "NFO-OPT", "lot_size": lot, "tick_size": "0.05"}


def test_same_day_twice_is_idempotent_and_days_extend_last_seen(tmp_path):
    m = InstrumentMaster(tmp_path / "m.sqlite3")
    rows = [row(101, "NIFTY26OCT22600CE")]
    m.ingest("NFO", date(2026, 10, 14), rows, "t")
    m.ingest("NFO", date(2026, 10, 14), rows, "t")
    m.ingest("NFO", date(2026, 10, 15), rows, "t")
    versions = m.token_history("NFO", 101)
    assert len(versions) == 1 and versions[0]["first_seen"] == "2026-10-14" and versions[0]["last_seen"] == "2026-10-15"


def test_a_reused_token_keeps_both_contract_identities(tmp_path):
    m = InstrumentMaster(tmp_path / "m.sqlite3")
    m.ingest("NFO", date(2026, 10, 1), [row(101, "NIFTY26OCT22600CE")], "t")
    m.ingest("NFO", date(2026, 11, 2), [row(101, "NIFTY26NOV23000PE", expiry="2026-11-24", strike="23000", typ="PE")], "t")
    assert [v["tradingsymbol"] for v in m.token_history("NFO", 101)] == ["NIFTY26OCT22600CE", "NIFTY26NOV23000PE"]
    assert m.as_of("NFO", date(2026, 10, 1))[0]["tradingsymbol"] == "NIFTY26OCT22600CE"
    assert m.as_of("NFO", date(2026, 11, 2))[0]["tradingsymbol"] == "NIFTY26NOV23000PE"
    assert m.as_of("NFO", date(2026, 10, 20)) == []                     # not listed on a day never loaded


def test_a_lot_size_change_is_a_new_version_answered_point_in_time(tmp_path):
    m = InstrumentMaster(tmp_path / "m.sqlite3")
    m.ingest("NFO", date(2025, 12, 30), [row(5, "NIFTY26JANFUT", typ="FUT", strike="0", lot="75")], "t")
    m.ingest("NFO", date(2026, 1, 2), [row(5, "NIFTY26JANFUT", typ="FUT", strike="0", lot="65")], "t")
    assert m.as_of("NFO", date(2025, 12, 30), "NIFTY26JANFUT")[0]["lot_size"] == 75
    assert m.as_of("NFO", date(2026, 1, 2), "NIFTY26JANFUT")[0]["lot_size"] == 65
    assert m.status()["exchanges"]["NFO"]["days"] == 2


def test_old_complete_days_are_compressed_never_deleted(tmp_path):
    for name in ("instruments-NFO-2026-10-13.csv", "instruments-NFO-2026-10-14.csv",
                 "instruments-NFO-2026-10-15-early.csv", "instruments-NFO-2026-10-15.csv"):
        (tmp_path / name).write_text(f"data {name}", encoding="utf-8")
    keep = tmp_path / "instruments-NFO-2026-10-15.csv"
    compress_old_dumps(tmp_path, "NFO", keep)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["instruments-NFO-2026-10-13.csv.gz", "instruments-NFO-2026-10-14.csv.gz",
                     "instruments-NFO-2026-10-15.csv"]
    with gzip.open(tmp_path / "instruments-NFO-2026-10-13.csv.gz", "rt", encoding="utf-8") as fh:
        assert fh.read() == "data instruments-NFO-2026-10-13.csv"


def test_client_folds_a_complete_list_and_records_failures(tmp_path):
    client = KiteClient(tmp_path)
    now = datetime(2026, 10, 15, 9, 0, tzinfo=IST)
    asyncio.run(client._fold_into_master("NFO", now.date(), now, [row(101, "NIFTY26OCT22600CE")]))
    assert client.master_error is None and client._master.status()["versions"] == 1
    broken = KiteClient(tmp_path / "file-not-dir")
    (tmp_path / "file-not-dir").write_text("x", encoding="utf-8")
    asyncio.run(broken._fold_into_master("NFO", now.date(), now, [row(1, "X")]))
    assert broken.master_error                                           # recorded, never raised
