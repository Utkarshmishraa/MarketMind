"""T-4303: packed_read hands the plain read's answer in ONE SQLite step (see ideas/tests/test_t4303_packed_reads.py for why)."""
import sqlite3

import pytest

from shared.observability import packed_read
from shared.observability.packed_read import packed_dicts, packed_rows, packed_tuples

AWKWARD = [(1, 0.1 + 0.2, 'quote " and \\ and\nnewline and é', None), (2, 1 / 3, '{"a": [1]}', 7), (3, 1e22, "", -5),
           (2 ** 62, 123456789.12345679, "x", 2.0), (None, -0.0, "[1,2]", 1e-300)]


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE t (a, b, c, d)")
    c.executemany("INSERT INTO t VALUES (?,?,?,?)", AWKWARD)
    return c


def test_the_packed_rows_are_the_plain_rows_exactly(conn):
    sql = "SELECT a, b, c, d FROM t ORDER BY rowid DESC"
    plain = [tuple(r) for r in conn.execute(sql)]
    packed = packed_rows(conn, sql, (), 4)
    assert packed == plain
    assert [type(v) for r in packed for v in r] == [type(v) for r in plain for v in r]     # int stays int, float float
    assert packed[-1][1] == 0.1 + 0.2 and packed[1][1] == 123456789.12345679                # json_array rounded these to 15 digits
    assert packed_tuples(conn, sql) == plain


def test_order_empty_and_names(conn):
    assert packed_rows(conn, "SELECT a FROM t WHERE a = ?", (-1,), 1) == []
    assert packed_tuples(conn, "SELECT a FROM t WHERE a = ?", (-1,)) == []
    got = packed_dicts(conn, "SELECT a AS 'group', c FROM t WHERE a < ? ORDER BY a DESC", (3,))
    assert got == [{"group": 2, "c": '{"a": [1]}'}, {"group": 1, "c": 'quote " and \\ and\nnewline and é'}]
    assert packed_dicts(conn, "SELECT * FROM t WHERE a = 1")[0].keys() == {"a", "b", "c", "d"}


def test_a_json_looking_text_value_stays_text(conn):
    row = packed_rows(conn, "SELECT json_extract('{\"k\": {\"x\": 1}}', '$.k') FROM t LIMIT 1", (), 1)
    assert row == [('{"x":1}',)]                                           # not a nested object: the plain read gives text


def test_a_blob_cell_falls_back_to_the_plain_read_and_a_real_error_is_raised(conn):
    conn.execute("INSERT INTO t VALUES (9, x'00ff', 'b', 1)")
    plain = [tuple(r) for r in conn.execute("SELECT a, b FROM t WHERE a = 9")]
    assert packed_rows(conn, "SELECT a, b FROM t WHERE a = 9", (), 2) == plain == [(9, b"\x00\xff")]
    assert packed_rows(conn, "SELECT a, hex(b) FROM t WHERE a = 9", (), 2) == [(9, "00FF")]
    with pytest.raises(sqlite3.OperationalError):
        packed_rows(conn, "SELECT a FROM no_such_table", (), 1)


def test_the_switch_interval_default_is_unchanged():
    assert packed_read.SWITCH_INTERVAL_DEFAULT_S == 0.001
