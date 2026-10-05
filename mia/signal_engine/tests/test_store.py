import sys
import threading
from datetime import date, datetime, timedelta, timezone

import pytest

from signal_engine import store as store_mod
from signal_engine.bars import IST
from signal_engine.spool import SpoolWriter, day_dir
from signal_engine.store import ParquetStore, StoreUnavailable, duckdb_views, safe_symbol
from signal_engine.types import Bar, Tick

UTC = timezone.utc
DAY = date(2026, 10, 6)


def bars(sym="NIFTY 50", n=10, base=100.0, source="TICKS"):
    t0 = datetime(2026, 10, 6, 9, 15, tzinfo=IST)
    return [Bar(sym, "1m", t0 + timedelta(minutes=i), base + i, base + i + 2, base + i - 1, base + i + 1, 10 * (i + 1),
                source, 3) for i in range(n)]


def test_missing_pyarrow_is_reported_not_crashed(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "pyarrow", None)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    with pytest.raises(StoreUnavailable, match="pyarrow"):
        ParquetStore(tmp_path).write_bars("X", DAY, bars())
    monkeypatch.setitem(sys.modules, "duckdb", None)
    with pytest.raises(StoreUnavailable, match="duckdb"):
        duckdb_views(tmp_path)


def test_safe_symbol_and_path_layout(tmp_path):
    assert safe_symbol("NIFTY 50") == "NIFTY_50" and safe_symbol("M&M") == "M&M" and safe_symbol("a/b\\c") == "a_b_c"
    p = ParquetStore(tmp_path).part_path("bars_1m", "NIFTY BANK", DAY)
    assert p.relative_to(tmp_path).as_posix() == "bars_1m/symbol=NIFTY_BANK/date=2026-10-06/part.parquet"


def test_bars_roundtrip_and_hive_read_by_duckdb(tmp_path):
    pytest.importorskip("pyarrow")
    duckdb = pytest.importorskip("duckdb")
    st = ParquetStore(tmp_path)
    st.write_bars("NIFTY 50", DAY, bars("NIFTY 50"))
    st.write_bars("RELIANCE", DAY, bars("RELIANCE", base=2500.0))
    st.write_bars("RELIANCE", DAY + timedelta(days=1), bars("RELIANCE", base=2600.0, n=3))
    assert st.read_bars("RELIANCE", DAY) == bars("RELIANCE", base=2500.0)
    con = duckdb_views(tmp_path)
    try:
        rows = con.execute("SELECT symbol, CAST(date AS VARCHAR), count(*), min(o), max(v) FROM bars_1m "
                           "GROUP BY 1, 2 ORDER BY 1, 2").fetchall()
        assert rows == [("NIFTY_50", "2026-10-06", 10, 100.0, 100), ("RELIANCE", "2026-10-06", 10, 2500.0, 100),
                        ("RELIANCE", "2026-10-07", 3, 2600.0, 30)]
        first = con.execute("SELECT strftime(ts_open AT TIME ZONE 'Asia/Kolkata', '%H:%M') FROM bars_1m "
                            "WHERE symbol='NIFTY_50' ORDER BY ts_open LIMIT 1").fetchone()
        assert first == ("09:15",)
        assert con.execute("SELECT count(*) FROM ticks").fetchone() == (0,)                 # empty kind: typed empty view
        with pytest.raises(duckdb.Error):                                                   # views are not writable
            con.execute("INSERT INTO bars_1m VALUES ('x', NULL, NULL, 1, 1, 1, 1, 1, 'x', 1)")
    finally:
        con.close()
    assert not list(tmp_path.rglob("*.duckdb")) and not list(tmp_path.rglob("*.wal"))       # no DB file, no lock


def test_write_is_atomic_leaves_no_partial_file_and_survives_a_failed_write(tmp_path, monkeypatch):
    pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    st = ParquetStore(tmp_path)
    path = st.write_bars("X", DAY, bars("X", n=5))
    before = path.read_bytes()
    real = pq.write_table

    def boom(table, where, **kw):
        real(table.slice(0, 1), where, **kw)                                                  # a partial tmp file appears...
        raise OSError("disk full")

    monkeypatch.setattr(pq, "write_table", boom)
    with pytest.raises(OSError):
        st.write_bars("X", DAY, bars("X", n=9))
    monkeypatch.setattr(pq, "write_table", real)
    assert path.read_bytes() == before                                                       # ...but the real file is intact
    assert [p.name for p in path.parent.iterdir()] == ["part.parquet"]                       # and the tmp file is cleaned


def test_a_reader_is_never_blocked_or_shown_a_partial_file_while_the_writer_rewrites(tmp_path):
    pytest.importorskip("pyarrow")
    duckdb = pytest.importorskip("duckdb")
    st = ParquetStore(tmp_path)
    st.write_bars("X", DAY, bars("X", n=5))
    stop, errors, counts = threading.Event(), [], []

    def writer():
        n = 5
        while not stop.is_set():
            n = 5 + (n - 4) % 60
            st.write_bars("X", DAY, bars("X", n=n))

    def reader():
        for _ in range(60):
            con = duckdb_views(tmp_path)
            try:
                counts.append(con.execute("SELECT count(*) FROM bars_1m").fetchone()[0])
            except Exception as exc:                                                         # noqa: BLE001
                errors.append(repr(exc))
            finally:
                con.close()

    tw, tr = threading.Thread(target=writer), threading.Thread(target=reader)
    tw.start(); tr.start(); tr.join(30); stop.set(); tw.join(10)
    assert not errors and len(counts) == 60 and min(counts) >= 5


def test_replace_bars_reconciliation_marks_hist_and_backfills(tmp_path):
    pytest.importorskip("pyarrow")
    st = ParquetStore(tmp_path)
    live = bars("X", n=5)
    st.write_bars("X", DAY, live)
    fix = [Bar("X", "1m", live[1].ts_open, 1, 2, 0.5, 1.5, 999, "HIST"),
           Bar("X", "1m", live[4].ts_open + timedelta(minutes=2), 7, 7, 7, 7, 7, "HIST_BACKFILL")]
    assert st.replace_bars("X", DAY, fix) == 2
    assert st.replace_bars("X", DAY, fix) == 0                                               # idempotent
    got = {b.ts_open.minute - 15: b for b in st.read_bars("X", DAY)}
    assert got[1].source == "HIST" and got[1].v == 999 and got[0].source == "TICKS" and got[6].source == "HIST_BACKFILL"
    assert len(got) == 6


def ticks_for(syms, n):
    out = []
    t0 = datetime(2026, 10, 6, 9, 15, tzinfo=IST)
    for i in range(n):
        for k, s in enumerate(syms):
            ts = (t0 + timedelta(seconds=i)).astimezone(UTC)
            out.append(Tick(k + 1, s, ts if i % 5 else None, ts + timedelta(milliseconds=2), 100.0 + i, 10 * i,
                            None if s.startswith("NIFTY") else 3, 99.0 if i == 0 else None))
    return out


def test_compact_ticks_is_verified_bounded_and_marks_the_spool(tmp_path):
    pytest.importorskip("pyarrow")
    duckdb = pytest.importorskip("duckdb")
    syms = ["NIFTY 50", "AAA", "BBB"]
    src = ticks_for(syms, 400)
    w = SpoolWriter(tmp_path / "s", fsync_every_s=0)
    w.append_many(src)
    w.close()
    st = ParquetStore(tmp_path / "s")
    counts = st.compact_ticks(DAY, buffer_rows=50, total_buffer_rows=120)                     # forces many small flushes
    assert counts == {"NIFTY_50": 400, "AAA": 400, "BBB": 400}
    assert (day_dir(tmp_path / "s", DAY) / ".compacted").exists()
    con = duckdb_views(tmp_path / "s")
    try:
        assert con.execute("SELECT symbol, count(*), min(seq), max(seq), count(ts_exchange), count(ltq) "
                           "FROM ticks GROUP BY 1 ORDER BY 1").fetchall() == [
            ("AAA", 400, 2, 1200 - 1, 320, 400), ("BBB", 400, 3, 1200, 320, 400), ("NIFTY_50", 400, 1, 1198, 320, 0)]
    finally:
        con.close()
    assert not [p for p in (tmp_path / "s").rglob("*") if ".tmp-" in p.name]
    again = ParquetStore(tmp_path / "s").compact_ticks(DAY)                                   # re-run is idempotent
    assert again == counts


def test_prune_retention(tmp_path):
    pytest.importorskip("pyarrow")
    st = ParquetStore(tmp_path, retention_days={"bars_1m": 10, "ticks": 2})
    for d in (date(2026, 9, 1), date(2026, 9, 28), date(2026, 10, 5)):
        st.write_bars("X", d, bars("X", n=2))
    removed = st.prune(date(2026, 10, 6))
    assert removed == ["bars_1m/symbol=X/date=2026-09-01"]
    assert st.part_path("bars_1m", "X", date(2026, 9, 28)).exists()
