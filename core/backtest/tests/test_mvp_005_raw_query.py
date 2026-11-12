"""MM-MVP-005 (T-3299): a replay query returns the stored raw packets of one instrument in a time window.

Old behaviour this fails on: the raw capture day (raw/date=*/raw-*.parquet) had no query at all; a replay had to read
every packet of the day by hand. Fixed packets, fixed times; no network, no Kite.
"""
from __future__ import annotations

import gzip
import json
import shutil
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from backtest.tools import raw_ticks
from collector import raw_capture as rc
from collector import raw_retention as rr

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 11, 10)
OPT, IDX, ODD = 5001, 256265, 7777          # ODD: a token the day's instrument list did not resolve
OPT_ID = "NFO:NIFTY26NOV24000CE"


def t(h, m, s=0):
    return datetime(2026, 11, 10, h, m, s, tzinfo=IST)


def us(dt):
    return int((dt - datetime(1970, 1, 1, tzinfo=timezone.utc)) / timedelta(microseconds=1))


def pkt(token, ex, ltp=100.0, mode="full"):
    p = {"tradable": True, "mode": mode, "instrument_token": token, "last_price": ltp}
    if ex is not None:
        p["exchange_timestamp"] = ex
        p["depth"] = {"buy": [{"quantity": 75, "price": ltp - 0.05, "orders": 1}],
                      "sell": [{"quantity": 150, "price": ltp + 0.05, "orders": 2}]}
    return p


class Book:
    source = {"NFO": "fixture"}
    missing: list = []

    def get(self, token):
        if token != OPT:
            return None
        return SimpleNamespace(instrument_id=OPT_ID, exchange="NFO", segment="NFO-OPT", tradingsymbol="NIFTY26NOV24000CE",
                               underlying="NIFTY", kind="option", expiry="2026-11-24", strike=24000.0,
                               option_type="CE")


def spool_file(root, name, records):
    d = root / rc.SPOOL_DIR / DAY.isoformat()
    d.mkdir(parents=True, exist_ok=True)
    path = d / name
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for seq, recv, packet in records:
            fh.write(rc.encode(seq, us(recv), 0, packet) + "\n")
    return path


def held(packet):
    """The packet as the spool holds it (datetimes as UTC epoch microseconds)."""
    return json.loads(rc.payload(packet))


@pytest.fixture()
def day(tmp_path):
    a = [
        (1, t(9, 20, 2), pkt(OPT, t(9, 20, 1), 101.0)),
        (2, t(9, 20, 1), pkt(IDX, t(9, 20, 0), 24000.0)),          # another instrument: never returned
        (3, t(9, 21, 5), pkt(OPT, t(9, 21, 4), 103.0)),
        (4, t(9, 21, 6), pkt(OPT, t(9, 20, 30), 102.0)),           # arrived late: replayed at its exchange time
        (5, t(9, 21, 6), pkt(OPT, t(9, 20, 30), 102.0)),           # a duplicate: kept as it came
        (6, t(9, 22, 0), pkt(OPT, None, 104.0, mode="ltp")),       # no exchange time: its receive time counts
        (7, t(9, 30, 0), pkt(OPT, t(9, 30, 0), 110.0)),            # after the window
        (8, t(9, 20, 3), pkt(ODD, t(9, 20, 3), 5.0)),
    ]
    b = [(9, t(9, 20, 59), pkt(OPT, t(9, 20, 59), 101.5))]        # a second writer file of the same day
    root = tmp_path / "data"
    for name, recs in (("raw-09-g1.ndjson.gz", a), ("raw-09-g2.ndjson.gz", b)):
        rc.compact_file(root, DAY, spool_file(root, name, recs), Book())
    return root, {seq: p for seq, _r, p in a + b}


def test_one_instrument_in_a_window_in_exchange_time_then_receive_order(day):
    root, by_seq = day
    got = raw_ticks.read(root, OPT_ID, t(9, 20), t(9, 25))
    assert got == [held(by_seq[s]) for s in (1, 4, 5, 9, 3, 6)]
    rows = raw_ticks.rows(root, OPT_ID, t(9, 20), t(9, 25))
    assert [r["seq"] for r in rows] == [1, 4, 5, 9, 3, 6]
    assert all(r["instrument_id"] == OPT_ID for r in rows)


def test_the_window_is_start_inclusive_end_exclusive(day):
    root, by_seq = day
    assert raw_ticks.read(root, OPT_ID, t(9, 20, 30), t(9, 21, 4)) == [held(by_seq[s]) for s in (4, 5, 9)]
    assert raw_ticks.read(root, OPT_ID, t(9, 25), t(9, 25)) == []


def test_an_unresolved_token_is_found_by_its_token(day):
    root, by_seq = day
    assert raw_ticks.read(root, ODD, t(9, 0), t(10, 0)) == [held(by_seq[8])]
    assert raw_ticks.read(root, "NFO:UNKNOWN", t(9, 0), t(10, 0)) == []


def test_a_reduced_day_reads_its_kept_ticks(day):
    root, by_seq = day
    folder = rc.raw_day_dir(root, DAY)
    files = rc.raw_day_files(root, DAY)
    (folder / rr.REDUCED_DIR).mkdir()
    import pyarrow as pa
    import pyarrow.parquet as pq
    pq.write_table(pa.concat_tables([pq.read_table(f) for f in files]), folder / rr.REDUCED_DIR / rr.KEPT_FILE)
    for f in files:
        f.unlink()
    assert raw_ticks.read(root, OPT_ID, t(9, 20), t(9, 25)) == [held(by_seq[s]) for s in (1, 4, 5, 9, 3, 6)]
    shutil.rmtree(folder / rr.REDUCED_DIR)
    assert raw_ticks.read(root, OPT_ID, t(9, 20), t(9, 25)) == []


def test_naive_times_are_refused(day):
    root, _ = day
    with pytest.raises(ValueError):
        raw_ticks.read(root, OPT_ID, datetime(2026, 11, 10, 9, 20), t(9, 25))
