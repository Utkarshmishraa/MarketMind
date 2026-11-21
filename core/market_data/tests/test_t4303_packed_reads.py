"""T-4303 (same root cause as ideas/tests/test_t4303_packed_reads.py): the market-data stores' reads fetched every row one at
a time, and every fetched row waits for an interpreter turn beside busy threads (5 ms each). Measured on copies of the live
stores (Linux, three busy threads beside them): one index's day of option rows (63,140 on the 19 Nov copy) 298 s row by row,
0.28 s packed; its 770 snapshot headers 4.3 s / 16 ms; the 1,540 chain totals 22 s / 37 ms; 689 history pieces 2.6 s / 52 ms. These tests count the
rows each read hands to Python (one turn each: the old reads handed over one per stored row, the fixed ones a constant) and
check the answers are the row-by-row answers. Every chain and bar is SIMULATED; no Kite."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

import pytest

from market_data import history_days as hd
from market_data import snapshots
from market_data.snapshots import SnapshotStore
from market_data.tests.test_t4145_day_rows_extend import DAY, FRONT, NOW, _record

MINUTES = 20


def _plain(conn, sql, args=(), width=None):
    return [tuple(r) for r in conn.execute(sql, args).fetchall()]


@pytest.fixture
def store(tmp_path):
    s = SnapshotStore(tmp_path / "s.db", clock=lambda: NOW)
    for m in range(MINUTES):
        _record(s, m)
    return s


@contextmanager
def counting(store):
    """Every row a read of the store fetches is counted: one count = one turn of the interpreter."""
    delivered = [0]
    real = store.connect

    def factory(cursor, row):
        delivered[0] += 1
        return row

    @contextmanager
    def connect():
        with real() as conn:
            conn.row_factory = factory
            try:
                yield conn
            finally:
                conn.row_factory = None
    store.connect = connect
    try:
        yield delivered
    finally:
        del store.connect


def test_a_days_option_rows_and_headers_reach_python_in_a_constant_number_of_rows(store):
    with counting(store) as delivered:
        rows = store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
        assert sum(len(legs) for part in rows.values() for legs in part.values()) == MINUTES * 42
        assert delivered[0] <= 4, f"{delivered[0]} rows reached Python for {MINUTES * 42} option rows (old: one per row)"
    with counting(store) as delivered:
        assert len(store.chain_headers("NIFTY", [DAY])) == MINUTES * 2
        assert delivered[0] <= 4, f"{delivered[0]} rows for {MINUTES * 2} headers (old: one per header)"
    with counting(store) as delivered:
        assert len(store.chain_totals("NIFTY", DAY, FRONT)) == MINUTES
        assert delivered[0] <= 4, f"{delivered[0]} rows for {MINUTES} snapshots' totals (old: two per snapshot)"
    with counting(store) as delivered:
        assert len(store.timeline("NIFTY", DAY, FRONT)) == MINUTES
        assert delivered[0] <= 6, f"{delivered[0]} rows for the per-minute timeline (old: one per minute)"


def test_the_row_by_row_reads_hand_python_a_row_per_option_row(store, monkeypatch):
    """The control: the old way of reading (what the test above fails on) hands over every row."""
    monkeypatch.setattr(snapshots, "packed_rows", _plain)
    with counting(store) as delivered:
        store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
        store.chain_headers("NIFTY", [DAY])
    assert delivered[0] >= MINUTES * 42


def test_the_packed_answers_are_the_row_by_row_answers(tmp_path, monkeypatch):
    def build(name):
        s = SnapshotStore(tmp_path / name, clock=lambda: NOW)
        for m in range(MINUTES):
            _record(s, m)
        return s

    def read(s):
        return (s.chain_rows("NIFTY", days=[DAY]), s.chain_rows("NIFTY", days=[DAY], expiry=FRONT, strikes=(24900.0, 25100.0)),
                s.chain_headers("NIFTY", [DAY]), s.chain_totals("NIFTY", DAY, FRONT), s.timeline("NIFTY", DAY, FRONT),
                s.previous_chain_oi("NIFTY", "2026-11-19"), s.gaps(DAY))
    packed = read(build("a.db"))
    monkeypatch.setattr(snapshots, "packed_rows", _plain)
    assert read(build("b.db")) == packed
    assert packed[0] and packed[2] and packed[3] and packed[4] and packed[5]


def test_history_pieces_come_back_exactly_with_their_compressed_candles(tmp_path, monkeypatch):
    """The candles are a BLOB (JSON cannot carry one): they travel as hex text; the stored piece comes back unchanged."""
    store = hd.DiskStore(tmp_path / "h.sqlite3", max_bytes=10_000_000)
    day0 = date(2026, 10, 1)
    made = {}
    for n in range(40):
        d = date(2026, 10, 1 + n % 28) if n < 28 else date(2026, 11, 1 + n - 28)
        candles = [[f"{d.isoformat()}T09:15:00+0530", 100.1 + n, 101.3, 99.9, 100.7, 5 + n]]
        made[d] = hd.Piece(datetime(d.year, d.month, d.day), datetime(d.year, d.month, d.day, 23, 59, 59),
                           datetime(d.year, d.month, d.day, 23, 59, 59), 0.1 + 0.2, candles)
    store.save(("777", "minute", 0), made)
    store.save(("778", "day", 0), {day0: made[day0]})
    delivered = [0]
    real_connect = store._connect

    def factory(cursor, row):
        delivered[0] += 1
        return row

    @contextmanager
    def connect():
        with real_connect() as conn:
            conn.row_factory = factory
            try:
                yield conn
            finally:
                conn.row_factory = sqlite3.Row
    monkeypatch.setattr(store, "_connect", connect)
    got = store.load(("777", "minute", 0), date(2026, 10, 1), date(2026, 11, 30))
    assert set(got) == set(made)
    assert all(got[d].candles == made[d].candles and got[d].fetched_at == 0.1 + 0.2 and got[d].lo == made[d].lo for d in made)
    assert delivered[0] <= 3, f"{delivered[0]} rows reached Python for {len(made)} held days (old: one per day)"
