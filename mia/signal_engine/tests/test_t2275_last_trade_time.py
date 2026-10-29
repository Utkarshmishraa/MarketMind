"""T-2275: the tick tape stores Kite's ``last_trade_time`` next to ``ts_exchange`` (SIMULATED ticks only).

Field: Kite Connect WebSocket full-mode quote packet bytes 44-48 "Last traded timestamp"
(https://kite.trade/docs/connect/v3/websocket/, retrieved 29 Oct 2026); pykiteconnect's KiteTicker hands it out as
``last_trade_time`` (a naive host-local datetime, like ``exchange_timestamp``). Old tapes (9-field spool lines, part
files without the column) must still read, with ``last_trade_time`` None, and the bars rebuilt from a tape must not
change."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from signal_engine.collector import tick_from_kite
from signal_engine.spool import SpoolWriter, decode, encode, replay_spool
from signal_engine.store import ParquetStore, duckdb_views
from signal_engine.types import Tick

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")
UTC = timezone.utc
DAY = date(2026, 10, 22)
SYM, TOKEN = "NIFTY26OCT22600CE", 9000
T0 = datetime(2026, 10, 22, 3, 49, 20, tzinfo=UTC)          # 09:19:20 IST


def ticks(with_ltt=True, n=200):
    out = []
    for i in range(n):
        at = T0 + timedelta(seconds=3 * i)
        out.append(Tick(TOKEN, SYM, at, at, 120.0 + (i % 7) * 0.05, 10_000 + 10 * i, 10, 110.0,
                        (at - timedelta(seconds=1)) if with_ltt else None))
    return out


def test_tick_from_kite_fills_last_trade_time_as_utc_and_none_without_it():
    local, traded = datetime(2026, 10, 22, 9, 15, 59), datetime(2026, 10, 22, 9, 14, 58)   # naive, as KiteTicker
    d = {"instrument_token": TOKEN, "last_price": 101.5, "exchange_timestamp": local, "last_trade_time": traded,
         "volume_traded": 10, "last_traded_quantity": 1, "ohlc": {"close": 100.0}}
    t = tick_from_kite(d, SYM, datetime.now(UTC))
    assert t.ts_exchange == local.astimezone(UTC) and t.last_trade_time == traded.astimezone(UTC)
    assert t.last_trade_time.tzinfo is not None
    d.pop("last_trade_time")
    assert tick_from_kite(d, SYM, datetime.now(UTC)).last_trade_time is None


def test_spool_round_trips_last_trade_time_and_reads_an_old_nine_field_line():
    t = ticks()[0]
    seq, back = decode(encode(7, t))
    assert seq == 7 and back == t and back.last_trade_time == T0 - timedelta(seconds=1)
    old = json.dumps([3, TOKEN, SYM, 1_761_105_000_000_000, 1_761_105_000_100_000, 120.5, 100, 1, 110.0])
    seq, back = decode(old)
    assert seq == 3 and back.last_trade_time is None and back.ltp == 120.5
    with pytest.raises(ValueError):
        decode(json.dumps([1, 2, 3]))


def test_a_spool_day_mixing_old_and_new_lines_replays_and_compacts_with_the_column(tmp_path):
    root = tmp_path / "mm"
    w = SpoolWriter(root, fsync_every_s=0)
    w.append_many(ticks())
    w.close()
    spool_file = next((root / "spool").rglob("ticks-*.ndjson"))
    first = json.loads(spool_file.read_text(encoding="utf-8").splitlines()[0])
    lines = spool_file.read_text(encoding="utf-8").splitlines()
    lines[0] = json.dumps(first[:9], separators=(",", ":"))            # a line written before T-2275
    spool_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    replayed = list(replay_spool(root, DAY))
    assert len(replayed) == 200 and replayed[0].last_trade_time is None and replayed[1].last_trade_time is not None
    counts = ParquetStore(root).compact_ticks(DAY, spool_root=root)
    assert sum(counts.values()) == 200
    table = pq.read_table(next((root / "ticks").rglob("*.parquet")))
    assert table.schema.field("last_trade_time").type == pa.timestamp("us", tz="UTC")
    col = table.column("last_trade_time").to_pylist()
    assert col[0] is None and col[1] == replayed[1].last_trade_time


def write_old_part(root, rows):
    """A tick part file exactly as the store wrote it before T-2275 (no last_trade_time column)."""
    old = pa.schema([("seq", pa.int64()), ("token", pa.int64()), ("ts_exchange", pa.timestamp("us", tz="UTC")),
                     ("ts_recv", pa.timestamp("us", tz="UTC")), ("ltp", pa.float64()), ("volume_cum", pa.int64()),
                     ("ltq", pa.int64()), ("prev_close", pa.float64())])
    path = ParquetStore(root).part_path("ticks", SYM, DAY)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pydict({
        "seq": list(range(1, len(rows) + 1)), "token": [t.token for t in rows],
        "ts_exchange": [t.ts_exchange for t in rows],
        "ts_recv": [t.ts_recv for t in rows], "ltp": [t.ltp for t in rows], "volume_cum": [t.volume_cum for t in rows],
        "ltq": [t.ltq for t in rows], "prev_close": [t.prev_close for t in rows]}, schema=old), path)


def test_old_and_new_tapes_rebuild_identical_bars_and_old_reads_null(tmp_path):
    from replay_lab.sandbox.ports import TICKS, tape_minutes
    old_data, new_data = tmp_path / "old", tmp_path / "new"
    write_old_part(old_data / "market_minds", ticks(with_ltt=False))
    w = SpoolWriter(new_data / "market_minds", fsync_every_s=0)
    w.append_many(ticks())
    w.close()
    ParquetStore(new_data / "market_minds").compact_ticks(DAY, spool_root=new_data / "market_minds")
    assert TICKS == "market_minds/ticks"
    old, new = tape_minutes(old_data, DAY, SYM), tape_minutes(new_data, DAY, SYM)
    assert old["bars"] and old["bars"] == new["bars"] and old["leases"] == new["leases"]
    assert all(t.last_trade_time is None for t in old["tape"])
    assert all(t.last_trade_time == t.ts_exchange - timedelta(seconds=1) for t in new["tape"])


def test_duckdb_view_reads_a_mix_of_old_and_new_part_files(tmp_path):
    pytest.importorskip("duckdb")
    root = tmp_path / "mm"
    write_old_part(root, ticks(with_ltt=False))
    w = SpoolWriter(root, fsync_every_s=0)
    w.append_many([Tick(1, "AAA", T0, T0, 10.0, 1, 1, 9.0, T0 - timedelta(seconds=2))])
    w.close()
    ParquetStore(root).compact_ticks(DAY, spool_root=root)
    con = duckdb_views(root)
    try:
        rows = con.execute("SELECT symbol, count(*), count(last_trade_time) FROM ticks GROUP BY symbol "
                           "ORDER BY symbol").fetchall()
    finally:
        con.close()
    assert rows == [("AAA", 1, 1), (SYM, 200, 0)]
