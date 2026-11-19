"""T-4081 (1): the append-only Kite charges log names the Kite account of every row, keyed (account, order reference).

Old code: no account column, so one order seen on both Kite accounts (Kite's docs do not say an order id is unique
across accounts) was one row, and the report could not be split by account. A log file made before the column is
rebuilt once with every row and id kept (account "" = not recorded, never guessed), still append-only.
SIMULATED answers shaped on market_data/kite_charges.py; no Kite, no network, no orders."""
from __future__ import annotations

import sqlite3

import pytest

from trades import kite_charges_log as kl

OLD_SCHEMA = """
CREATE TABLE kite_charges_checks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, order_ref TEXT NOT NULL, recorded_at TEXT NOT NULL,
  exchange TEXT, tradingsymbol TEXT, transaction_type TEXT, product TEXT, quantity REAL NOT NULL,
  average_price REAL NOT NULL, status TEXT NOT NULL, kite_total REAL NOT NULL, model_total REAL, diff_total REAL,
  kite_json TEXT NOT NULL, model_json TEXT, source TEXT,
  UNIQUE (day, order_ref, quantity, average_price, kite_total));
CREATE INDEX kite_charges_checks_day ON kite_charges_checks(day, order_ref, id);
CREATE TRIGGER kite_charges_checks_no_update BEFORE UPDATE ON kite_charges_checks
  BEGIN SELECT RAISE(ABORT, 'kite_charges_checks is append-only (T-3370)'); END;
CREATE TRIGGER kite_charges_checks_no_delete BEFORE DELETE ON kite_charges_checks
  BEGIN SELECT RAISE(ABORT, 'kite_charges_checks is append-only (T-3370)'); END;
"""


def _row(ref, kite, ours, day="2026-11-18"):
    return {"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000CE", "transaction_type": "BUY", "product": "NRML",
            "quantity": 75, "average_price": 100.0, "day": day, "order_ref": ref, "status": "OK",
            "kite": {"total": kite, "stt": 10.0}, "model": {"total": ours, "stt": 10.0}, "diff": {"total": ours - kite}}


def body(account, *rows):
    out = {"orders": list(rows), "summary": {}, "source": "KITE_CHARGES_CALCULATION",
           "fetched_at": "2026-11-18T15:40:00+05:30"}
    if account is not None:
        out["account"] = account
    return out


def test_the_same_order_reference_on_two_accounts_is_two_rows_each_named(tmp_path):
    db = tmp_path / "log.sqlite3"
    assert kl.record(body("primary", _row("same", 30.0, 31.0)), db) == 1
    assert kl.record(body("second", _row("same", 30.0, 31.0)), db) == 1, "old key (day, order): the second was dropped"
    assert kl.record(body("second", _row("same", 30.0, 31.0)), db) == 0, "a repeat read of one account adds nothing"
    rows = kl.latest(db)
    assert sorted((r["account"], r["order_ref"]) for r in rows) == [("primary", "same"), ("second", "same")]


def test_the_report_splits_modelled_vs_kite_by_account(tmp_path, capsys):
    db = tmp_path / "log.sqlite3"
    kl.record(body("primary", _row("a", 30.0, 31.0)), db)
    kl.record(body("second", _row("b", 100.0, 98.0)), db)
    kl.record(body(None, _row("c", 10.0, 10.0)), db)
    out = kl.summary(kl.latest(db))
    assert {k: v["diff"] for k, v in out["accounts"].items()} == {"": 0.0, "primary": 1.0, "second": -2.0}
    assert out["all"]["orders"] == 3
    assert kl.main(["--db", str(db)]) == 0
    printed = capsys.readouterr().out
    assert "account primary: 1 orders" in printed and "account second: 1 orders" in printed


def test_a_log_made_before_the_column_is_rebuilt_once_with_every_row_and_id_kept(tmp_path):
    db = tmp_path / "old.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.executescript(OLD_SCHEMA)
        for ref in ("o1", "o2", "o3"):
            conn.execute("INSERT INTO kite_charges_checks (day, order_ref, recorded_at, quantity, average_price, status, "
                         "kite_total, model_total, kite_json, model_json) VALUES ('2026-11-17', ?, 't', 75, 100, 'OK', "
                         "30, 31, '{\"total\": 30}', '{\"total\": 31}')", (ref,))
        conn.execute("DELETE FROM sqlite_sequence")
        conn.execute("INSERT INTO sqlite_sequence VALUES ('kite_charges_checks', 3)")
    old = kl.latest(db)
    assert [(r["order_ref"], r["account"]) for r in old] == [("o1", ""), ("o2", ""), ("o3", "")]
    with sqlite3.connect(db) as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM kite_charges_checks ORDER BY id")] == [1, 2, 3]
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'kite_charges_checks_old'").fetchone()
    assert kl.record(body("second", _row("o1", 30.0, 31.0, day="2026-11-17")), db) == 1, "keyed by account now"
    with sqlite3.connect(db) as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM kite_charges_checks ORDER BY id")] == [1, 2, 3, 4]
        for sql in ("UPDATE kite_charges_checks SET kite_total = 0", "DELETE FROM kite_charges_checks"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(sql)
    assert kl.latest(db) and len(kl.latest(db)) == 4     # a second open does not rebuild again


def test_a_rebuild_that_loses_a_row_is_refused_and_the_old_table_kept(tmp_path, monkeypatch):
    db = tmp_path / "old.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.executescript(OLD_SCHEMA)
        conn.execute("INSERT INTO kite_charges_checks (day, order_ref, recorded_at, quantity, average_price, status, "
                     "kite_total, kite_json) VALUES ('2026-11-17', 'o1', 't', 75, 100, 'OK', 30, '{}')")
    monkeypatch.setattr(kl, "OLD_COLUMNS", kl.OLD_COLUMNS)   # same columns; make the copy lose the row
    real = kl.TABLE
    monkeypatch.setattr(kl, "TABLE", real + "CREATE TRIGGER lose AFTER INSERT ON kite_charges_checks "
                        "BEGIN DELETE FROM kite_charges_checks; END;")
    with pytest.raises(RuntimeError, match="rebuild refused"):
        kl.latest(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM kite_charges_checks").fetchone()[0] == 1
        assert "account" not in [r[1] for r in conn.execute("PRAGMA table_info(kite_charges_checks)")]
