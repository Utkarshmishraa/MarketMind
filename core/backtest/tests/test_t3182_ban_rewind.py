"""T-3182: the 4 Nov replay ran 2 minutes against about 25, 5 alerts against 186 live, and still said Done.

Cause, from the 6 Nov copy of the store: the list for 4 Nov shows loaded_at 4 Nov 16:00 IST (BATCH), with no earlier OK fetch; set_ban_list
re-stamped the load on every reload, so the rewind deleted it and the ban gate failed closed for every stock option, silently. Fixed
clock via the store's rows; a sandbox copy on tmp_path."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

import shared.session
from backtest.sandbox import report as report_module
from backtest.sandbox import run_day
from ideas.ban_list import BanListStore

IST = shared.session.IST
DAY = date(2026, 11, 4)
OPEN = datetime(2026, 11, 4, 9, 15, tzinfo=IST)


def _stamp(db, column_value: str) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE fno_ban_list_loads SET loaded_at = ?", (column_value,))
        conn.execute("UPDATE fno_ban_list SET added_at = ?", (column_value,))


def test_a_reload_keeps_when_the_list_was_first_known(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    store = BanListStore(db)
    store.initialize()
    store.set_ban_list(["SAIL", "IEX"], DAY, source="NSE")
    _stamp(db, "2026-11-03T13:30:00+00:00")                 # 19:00 IST the evening before
    store.set_ban_list(["SAIL", "IEX", "RBLBANK"], DAY, source="NSE")     # the 16:00 batch reload
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT loaded_at FROM fno_ban_list_loads").fetchone()[0] == "2026-11-03T13:30:00+00:00"
        rows = dict(conn.execute("SELECT symbol, added_at FROM fno_ban_list"))
    assert rows["SAIL"] == "2026-11-03T13:30:00+00:00" and rows["RBLBANK"] != "2026-11-03T13:30:00+00:00"
    assert store.loaded(DAY)


def _copy_with_list(tmp_path, loaded_at: str):
    db = tmp_path / "orchestrator.sqlite3"
    store = BanListStore(db)
    store.initialize()
    store.set_ban_list(["SAIL"], DAY, source="NSE")
    _stamp(db, loaded_at)
    return db


def test_a_list_first_known_before_the_open_survives_the_rewind(tmp_path):
    db = _copy_with_list(tmp_path, "2026-11-03T13:30:00+00:00")
    report = run_day.rewind(db, DAY, OPEN)
    assert report["ban_list_known_at_open"] is True and BanListStore(db).loaded(DAY)


def test_a_list_only_known_later_is_flagged_and_the_gate_stays_closed(tmp_path):
    db = _copy_with_list(tmp_path, "2026-11-04T10:30:05+00:00")
    report = run_day.rewind(db, DAY, OPEN)
    assert report["ban_list_known_at_open"] is False and not BanListStore(db).loaded(DAY)


def test_a_replay_far_from_live_says_so_either_way():
    assert "5 alerts in this replay against 186 live" in report_module.far_from_live(5, 186)
    assert report_module.far_from_live(186, 5)
    assert report_module.far_from_live(150, 186) is None      # close enough
    assert report_module.far_from_live(1, 6) is None          # too few to judge
    assert report_module.far_from_live(5, None) is None       # no live record to compare
