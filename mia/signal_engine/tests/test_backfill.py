import json
from datetime import date, datetime, timedelta

import pytest

pytest.importorskip("pyarrow")
pytest.importorskip("duckdb")

from signal_engine import backfill as bf
from signal_engine.bars import IST
from signal_engine.store import ParquetStore
from signal_engine.types import Bar
from signal_engine.warmup import load_minute_history

D1, D2, D3 = date(2026, 10, 1), date(2026, 10, 5), date(2026, 10, 6)


def candles(day, n=10, base=100):
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [[(t0 + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530"), base + i, base + i + 2, base + i - 1,
             base + i + 1, 10 * (i + 1)] for i in range(n)]


def write_hist(dirpath, name, days, symbol=None):
    cs = [c for d in days for c in candles(d)]
    (dirpath / f"{name}.json").write_text(json.dumps({"symbol": symbol or name, "kind": "STOCK", "candles": cs}))


def live_bars(sym, day):
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Bar(sym, "1m", t0 + timedelta(minutes=i), 500.0, 501.0, 499.0, 500.5, 7, "TICKS", 4) for i in range(3)]


@pytest.fixture
def dirs(tmp_path):
    h, s = tmp_path / "minute", tmp_path / "store"
    h.mkdir()
    write_hist(h, "AAA", [D1, D2, D3])
    write_hist(h, "NIFTY_50", [D1, D2], symbol="NIFTY 50")
    return h, s


def test_backfill_writes_partitions_with_sidecar_and_tag(dirs):
    h, s = dirs
    res = bf.backfill(s, h)
    assert (res.written, res.skipped_live, res.skipped_backfilled, res.symbols) == (5, 0, 0, 2) and not res.errors
    st = ParquetStore(s)
    assert bf.partition_source(st, "AAA", D2) == "BACKFILL" and bf.partition_source(st, "ZZZ", D2) is None
    side = json.loads(bf.sidecar_path(st, "NIFTY 50", D1).read_text())
    assert side["source"] == "BACKFILL" and side["rows"] == 10 and side["origin"] == "NIFTY_50.json"
    got = st.read_bars("NIFTY 50", D1)
    assert len(got) == 10 and {b.source for b in got} == {"HIST_BACKFILL"} and got[0].ts_open == datetime(2026, 10, 1, 9, 15, tzinfo=IST)


def test_idempotent_and_resumable(dirs):
    h, s = dirs
    bf.backfill(s, h)
    st = ParquetStore(s)
    p = st.part_path("bars_1m", "AAA", D2)
    m = p.stat().st_mtime_ns
    again = bf.backfill(s, h)
    assert (again.written, again.skipped_backfilled) == (0, 5) and p.stat().st_mtime_ns == m
    p.unlink()                                                   # crash between sidecar and part: sidecar only
    assert bf.partition_source(st, "AAA", D2) is None
    fixed = bf.backfill(s, h)
    assert fixed.written == 1 and p.exists()


def test_live_partition_is_never_overwritten(dirs):
    h, s = dirs
    st = ParquetStore(s)
    st.write_bars("AAA", D2, live_bars("AAA", D2))
    res = bf.backfill(s, h)
    assert res.skipped_live == 1 and res.written == 4
    assert bf.partition_source(st, "AAA", D2) == "LIVE" and not bf.sidecar_path(st, "AAA", D2).exists()
    assert [b.source for b in st.read_bars("AAA", D2)] == ["TICKS"] * 3


def test_range_symbols_and_dry_run(dirs):
    h, s = dirs
    assert bf.backfill(s, h, D2, D2, ["aaa"], dry_run=True).written == 1
    assert not (s / "bars_1m").exists()
    res = bf.backfill(s, h, D2, D3, ["AAA"])
    assert res.written == 2 and bf.partition_source(ParquetStore(s), "AAA", D1) is None
    assert bf.backfill(s, h, symbols=["NIFTY 50"]).written == 2          # symbol with a space matches its file stem


def test_unreadable_file_is_reported(dirs):
    h, s = dirs
    (h / "BAD.json").write_text("{not json")
    res = bf.backfill(s, h)
    assert res.errors == ["BAD"] and res.written == 5


def test_view_returns_backfill_and_live_together(dirs):
    h, s = dirs
    st = ParquetStore(s)
    st.write_bars("AAA", D3, live_bars("AAA", D3))
    bf.backfill(s, h, symbols=["AAA"])
    assert bf.view_sessions(s, "AAA") == [D1, D2, D3]
    allbars = bf.view_bars(s, "AAA")
    assert len(allbars) == 10 + 10 + 3 and allbars == sorted(allbars, key=lambda b: b.ts_open)
    assert {b.source for b in allbars} == {"HIST_BACKFILL", "TICKS"}
    assert len(bf.view_bars(s, "AAA", upto=D3)) == 20 and len(bf.view_bars(s, "AAA", max_sessions=2)) == 13
    assert bf.view_bars(s, "AAA", max_sessions=1)[0].ts_open.date() == D3
    assert bf.view_bars(s / "nothing", "AAA") == []


def test_warmup_reads_through_the_view_for_gaps_only(dirs):
    h, s = dirs
    bf.backfill(s, h, symbols=["AAA"])                           # store holds D1, D2, D3
    f = h / "AAA.json"
    write_hist(h, "AAA", [D2])                                   # file lost D1 (older) -> store fills it; file wins on D2
    got = load_minute_history(f, D3, store_root=s)
    assert sorted({b.ts_open.date() for b in got}) == [D1, D2] and len(got) == 20
    assert {b.source for b in got if b.ts_open.date() == D2} == {"HIST"}
    assert {b.source for b in got if b.ts_open.date() == D1} == {"HIST_BACKFILL"}
    assert len(load_minute_history(f, D3)) == 10                 # default behaviour unchanged
    write_hist(h, "AAA", [D1])                                   # newer sessions are NOT taken from the store
    assert {b.ts_open.date() for b in load_minute_history(f, D3 + timedelta(days=1), store_root=s)} == {D1}
    f.unlink()                                                   # missing file: the store supplies everything
    assert len(load_minute_history(f, D3, store_root=s)) == 20
    assert load_minute_history(f, D3) == []
    assert load_minute_history(f, D3, store_root=s / "nothing") == []


def test_cli_dry_run(dirs, capsys):
    h, s = dirs
    assert bf.main(["--data-dir", str(h), "--root", str(s), "--dry-run", "--from", "2026-10-05"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True and out["written"] == 3
