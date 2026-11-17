"""T-2125 index audit, ideas store (decisions database). The store's own initialize() builds the schema; the reads are
captured from the real methods (sqlite3 trace, parameters expanded) where they can run on an empty store, and copied
from store.py where they need a saved idea. Measured on a 10,000-idea / 50,000-event test copy (best of 7, /dev/shm):

  /ideas newest page (no session)        5.37 ms SCAN ideas + TEMP B-TREE  -> walk of ideas_entry under LIMIT
  /ideas?session page                    0.33 ms SCAN ideas + TEMP B-TREE  -> SEARCH ideas_session_symbol
  save-time sibling check / arbiter      0.36 ms SCAN ideas (per saved idea) -> SEARCH ideas_session_symbol
  outcomes(session)                      0.47 ms SCAN idea_outcomes + TEMP B-TREE -> SEARCH idea_outcomes_session
"""
from __future__ import annotations

import sqlite3

import pytest

from ideas.ideas.store import IdeaStore
from shared.observability import sqlite_pool

DAY = "2026-10-28"
# T-2300: the list's page read, wrapped as one JSON row (ideas.sqlite_rows.rows_at_once); its plan is the inner read's
ROWS = """SELECT json_group_array(json_array(_n, CASE WHEN typeof("payload_json")"""


def _plan(conn: sqlite3.Connection, sql: str, args=()) -> str:
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


@pytest.fixture()
def store(tmp_path):
    s = IdeaStore(tmp_path / "ideas.sqlite3", "REPLAY")
    s.initialize()
    return s


def _captured(monkeypatch, call, prefix: str) -> list[str]:
    seen: list[str] = []
    real = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.set_trace_callback(seen.append)
        return conn

    sqlite_pool.close_all()   # T-2930: the store reads on the thread's pooled connection; reopen it traced
    monkeypatch.setattr(sqlite3, "connect", connect)
    call()
    monkeypatch.setattr(sqlite3, "connect", real)
    sqlite_pool.close_all()
    found = [s for s in seen if s.lstrip().startswith(prefix)]
    assert found, f"no statement starting {prefix!r} in {seen}"
    return found


def test_the_ideas_list_reads_by_session_and_entry_time_through_an_index(store, monkeypatch):
    by_day = _captured(monkeypatch, lambda: store.ideas(session=DAY, limit=50), ROWS)
    newest = _captured(monkeypatch, lambda: store.ideas(limit=50), ROWS)
    conn = sqlite3.connect(store.database_path)
    day_plan, newest_plan = _plan(conn, by_day[0]), _plan(conn, newest[0])
    conn.close()
    assert "SCAN ideas" not in day_plan and "ideas_session_symbol" in day_plan, day_plan
    assert "ideas_entry" in newest_plan, newest_plan   # an ordered walk of the index under LIMIT, never a table scan
    assert "USE TEMP B-TREE FOR ORDER BY" not in newest_plan, newest_plan


def test_per_session_symbol_reads_on_save_use_the_session_index(store):
    conn = sqlite3.connect(store.database_path)
    siblings = _plan(conn, "SELECT idea_id, payload_json FROM ideas WHERE mode=? AND opened_session=? AND symbol=? AND kind=?"
                           " AND side=? AND idea_id<>? AND status IN (?,?)",
                     ("LIVE", DAY, "INFY", "OPTION", "LONG", "x", "EXPIRED", "STOP_HIT"))   # store.py same-symbol siblings
    arbiter = _plan(conn, "SELECT idea_id, kind, side, status, payload_json FROM ideas WHERE mode=? AND opened_session=?"
                          " AND symbol=? AND idea_id<>? AND status IN (?,?)", ("LIVE", DAY, "INFY", "x", "ACTIVE", "NEW"))
    quiet = _plan(conn, "SELECT idea_id, family, entry_at FROM ideas WHERE mode=? AND opened_session=?", ("LIVE", DAY))
    conn.close()
    for plan in (siblings, arbiter, quiet):
        assert "SCAN ideas" not in plan and "ideas_session_symbol" in plan, plan


def test_outcomes_of_a_session_use_an_index(store, monkeypatch):
    outcomes = _captured(monkeypatch, lambda: store.outcomes(session=DAY), "SELECT * FROM idea_outcomes")
    conn = sqlite3.connect(store.database_path)
    outcome_plan = _plan(conn, outcomes[0])
    conn.close()
    assert "idea_outcomes_session" in outcome_plan and "TEMP B-TREE" not in outcome_plan, outcome_plan


def test_t3341_the_signal_plan_reads_only_the_open_ideas_through_an_index(store, monkeypatch):
    """T-3341 (in-app timing 12 Nov: GET /api/ideas/signal-plan 605 ms against 500 ms, in the session): the Tracker's
    recheck of a held leg (store.latest_signal_plan) walked the whole ideas table newest first by entry_at and read
    each row's payload to find the few open ideas; with no open idea on the contract (the usual answer) it read every
    idea. Now it searches the open ideas of the mode and side by index."""
    from ideas.ideas.picks_rows import OPEN_STATUSES
    read = _captured(monkeypatch, lambda: store.latest_signal_plan("NIFTY26NOV23450CE", "BUY", OPEN_STATUSES),
                     "SELECT idea_id, status, entry_at, payload_json FROM ideas")
    conn = sqlite3.connect(store.database_path)
    plan = _plan(conn, read[0])
    conn.close()
    assert "SCAN ideas" not in plan and "ideas_status_mode_side" in plan, plan
