"""T-4303 (the same root cause as test_t4303_packed_reads.py): the alert service's reads (ideas/alerts/service.py) fetched
every row one at a time, and every fetched row waits for an interpreter turn beside busy threads (5 ms each). Measured on a
copy of the live store, three busy threads beside it: one session's 483 alerts 8.5 s, 1,127 inbox rows 28 s, 400 alert ids
7.2 s; packed into one SQLite step 43 ms, 92 ms and 32 ms. These tests count the rows each read hands to Python (one turn
each: the old reads handed over one per stored row, the fixed ones a constant) and check the answers are the row-by-row
answers (same values, same order, floats exact)."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import timedelta

import pytest

from ideas.alerts import service
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t911_alert_service import CFG, T0, _fact

N = 60


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    with s.connect() as conn:
        for i in range(N):
            out = service.report_in(conn, _fact(subject=f"pos:P-SIM-{i}", ref=f"r{i}", at=T0 + timedelta(seconds=i)),
                                    T0 + timedelta(seconds=i), cfg=CFG)
            assert out["decision"] != "DUPLICATE"
        conn.execute("UPDATE alerts SET data_age_s=?, entry=?", (0.1 + 0.2, 1 / 3))   # exact doubles that 15 digits would round
    return s


@contextmanager
def counting(store):
    """A connection of the store whose every fetched row is counted: one count = one turn of the interpreter."""
    delivered = [0]

    def factory(cursor, row):
        delivered[0] += 1
        return sqlite3.Row(cursor, row)
    with store.connect() as conn:
        conn.row_factory = factory
        yield conn, delivered


def _row_by_row(monkeypatch):
    """The old reads: every row fetched one at a time (what _dicts and the tuple reads did before)."""
    def dicts(conn, sql, args=()):
        cur = conn.execute(sql, args)
        names = [c[0] for c in cur.description]
        return [dict(zip(names, tuple(row))) for row in cur.fetchall()]

    def tuples(conn, sql, args=()):
        return [tuple(row) for row in conn.execute(sql, args).fetchall()]
    monkeypatch.setattr(service, "_dicts", dicts)
    monkeypatch.setattr(service, "_tuples", tuples)


def _ids(store):
    with store.connect() as conn:
        return [r[0] for r in conn.execute("SELECT alert_id FROM alerts ORDER BY alert_id")]


def test_a_read_of_many_alerts_hands_python_a_constant_number_of_rows(store):
    ids, refs = _ids(store), [f"r{i}" for i in range(N)]
    with counting(store) as (conn, delivered):
        rows, ref_sets = service._rows_and_refs(conn, ids)
        assert len(rows) == N and sum(len(v) for v in ref_sets.values()) == N
        assert delivered[0] <= 4, f"{delivered[0]} rows reached Python for {N} alerts (old: one per alert and per reference)"
    with counting(store) as (conn, delivered):
        found = service.by_refs(conn, refs, T0 + timedelta(minutes=1))
        assert len(found) == N and all(v["alert"] for v in found.values())
        assert delivered[0] <= 4, f"by_refs: {delivered[0]} rows (old: one per reference, one per alert)"
    with counting(store) as (conn, delivered):
        assert service.delivery_read(conn, "2026-10-19")["today"]["alerts"] == N
        # ONE packed read for the session's critical and action alerts; each alert's own delivery chain is a few rows
        assert delivered[0] <= 2 * N + 3, f"{delivered[0]} rows (old: one per alert on top of the chains)"


def test_the_row_by_row_reads_hand_python_a_row_per_alert_and_per_reference(store, monkeypatch):
    """The control: the old way of reading (what the two tests above fail on) hands over every row."""
    _row_by_row(monkeypatch)
    with counting(store) as (conn, delivered):
        service._rows_and_refs(conn, _ids(store))
    assert delivered[0] >= 2 * N


@pytest.mark.parametrize("read", ["rows_and_refs", "by_refs", "ack_rows", "get", "open_desk_checks", "delivery"])
def test_the_packed_answers_are_the_row_by_row_answers(store, monkeypatch, read):
    ids = _ids(store)

    def run():
        with store.connect() as conn:
            if read == "rows_and_refs":
                return service._rows_and_refs(conn, ids)
            if read == "by_refs":
                return service.by_refs(conn, [f"r{i}" for i in range(N)], T0 + timedelta(minutes=1))
            if read == "ack_rows":
                return service.ack_rows_for(conn, [f"r{i}" for i in range(N)])
            if read == "get":
                return [service.get(conn, i) for i in ids]
            if read == "open_desk_checks":
                return service._open_desk_checks(conn, T0)
            return service.delivery_read(conn, "2026-10-19")
    packed = run()
    _row_by_row(monkeypatch)
    plain = run()
    assert packed == plain
    if read == "get":
        assert packed[0]["data_age_s"] == 0.1 + 0.2 and packed[0]["entry"] == 1 / 3     # all 17 digits kept


def test_a_blob_cell_reads_as_the_plain_read_does(store):
    with store.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS t_blob (k TEXT, b BLOB)")
        conn.execute("INSERT INTO t_blob VALUES ('a', x'00ff10')")
        assert service._dicts(conn, "SELECT k, b FROM t_blob") == [{"k": "a", "b": b"\x00\xff\x10"}]
        assert service._dicts(conn, "SELECT k, hex(b) AS b FROM t_blob") == [{"k": "a", "b": "00FF10"}]
