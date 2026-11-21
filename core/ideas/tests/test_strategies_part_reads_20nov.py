"""Live 20 Nov 2026 (lead finding, no ticket yet 02:07: System > Strategies build_ms 4,321 against 154 at 00:55, before the plain-words System cards
joined): every build, every 30 s, read again what a finished session never changes: ten sessions of lane counts, the whole
session's lane log (seven JSON paths a row), every write-once research file and every stock bar folder. Now each is read once
and only what can have changed is read again. The tests COUNT the reads on a copy (a temporary store and folders, never a
live file) and fail on the old code, which read the same things on every build. SIMULATED rows, fixed clock."""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from ideas.ideas.store import IdeaStore
from ideas.system_view import strategies as st

IST = timezone(timedelta(hours=5, minutes=30))
TODAY, YESTERDAY = "2026-11-19", "2026-11-18"


@pytest.fixture(autouse=True)
def _fresh_caches():
    for kept in (st._HISTORY_KEPT, st._ROWS_KEPT, st._ALERTS_KEPT, st._REGISTRY_KEPT, st._BARS_KEPT):
        kept.clear()
    yield
    for kept in (st._HISTORY_KEPT, st._ROWS_KEPT, st._ALERTS_KEPT, st._REGISTRY_KEPT, st._BARS_KEPT):
        kept.clear()


class Counting:
    """Wraps a store's connect(): every SQL statement run through it is recorded."""

    def __init__(self, store):
        self.sql, self._connect = [], store.connect
        store.connect = self.connect

    @contextmanager
    def connect(self):
        with self._connect() as conn:
            conn.set_trace_callback(self.sql.append)
            yield conn

    def reads_of(self, text: str) -> int:
        return sum(1 for q in self.sql if text in q)


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _log(store, trigger, state, session, minute, check=None):
    at = (datetime(2026, 11, 19, 9, 30, tzinfo=IST) + timedelta(minutes=minute)).isoformat()
    with store.connect() as conn:
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, level, bar_close_at, fired_at, delay_s, work_s, tradingsymbol, quote_json,"
                     " levels_json, idea_id, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("LIVE", session, trigger, state, check, "", "watchlist", "WATCH", "NIFTY", "CE", None, at, at, 1.0,
                      0.1, None, json.dumps({"audit": {"scenario": None, "regime": {"state": "uptrend"}}}), "{}", None, None))


def test_the_earlier_sessions_counts_are_read_once_not_on_every_build(store):
    for i in range(3):
        _log(store, f"{YESTERDAY}-{i}", "ALERTED" if i == 0 else "REFUSED", YESTERDAY, i, None if i == 0 else "spread")
    spy = Counting(store)
    first = st.lane_history(store, TODAY)
    second = st.lane_history(store, TODAY)
    assert first == second == [{"session": YESTERDAY, "candidates": 3, "alerts": 1}]
    assert spy.reads_of("GROUP BY session") == 1                     # old code: one read a build
    second[0]["alerts"] = 99                                          # a caller's edit never reaches the kept copy
    assert st.lane_history(store, TODAY)[0]["alerts"] == 1


def test_the_lane_log_is_read_for_the_new_rows_only_and_gives_the_same_rows_as_one_full_read(store):
    _log(store, "t1", "RETRY", TODAY, 5, "price")
    _log(store, "t2", "ALERTED", TODAY, 7)
    spy = Counting(store)
    first = st.lane_rows(store, TODAY)
    again = st.lane_rows(store, TODAY)                                 # nothing new: the same rows
    assert first == again and [r["trigger_id"] for r in first] == ["t1", "t2"]
    _log(store, "t1", "REFUSED", TODAY, 6, "spread")                  # written later, decided earlier than t2's row
    grown = st.lane_rows(store, TODAY)
    st._ROWS_KEPT.clear()
    assert grown == st.lane_rows(store, TODAY)                        # exactly what one full read says, in its order
    assert [(r["trigger_id"], r["state"]) for r in grown] == [("t1", "RETRY"), ("t1", "REFUSED"), ("t2", "ALERTED")]


def test_a_second_build_asks_the_store_for_nothing_a_finished_session_holds(store):
    for session in (YESTERDAY, TODAY):
        _log(store, f"{session}-a", "ALERTED", session, 1)
        _log(store, f"{session}-r", "REFUSED", session, 2, "spread")
    spy = Counting(store)
    for _ in range(2):
        st.lane_history(store, TODAY)
    assert spy.reads_of("GROUP BY session") == 1
    st.timing_block(store, YESTERDAY, finished=True)
    n = len(spy.sql)
    st.timing_block(store, YESTERDAY, finished=True)
    assert len(spy.sql) == n                                          # old code: the chain of a finished session read every build


def test_write_once_research_files_are_parsed_once(tmp_path, monkeypatch):
    for kind, names in (("strategies", ("a", "b")), ("experiments", ("c",))):
        folder = tmp_path / kind
        folder.mkdir()
        for name in names:
            (folder / f"{name}.json").write_text(json.dumps({"id": name, "recorded_at": name}), encoding="utf-8")
    parsed = []
    real = json.loads
    monkeypatch.setattr(st.json, "loads", lambda text, *a, **k: parsed.append(1) or real(text, *a, **k))
    first = st.read_registry(tmp_path)
    assert len(parsed) == 3
    assert st.read_registry(tmp_path) == first and len(parsed) == 3   # old code: three parses a build
    (tmp_path / "strategies" / "d.json").write_text(json.dumps({"id": "d", "recorded_at": "d"}), encoding="utf-8")
    assert [e["id"] for e in st.read_registry(tmp_path)["strategies"]] == ["a", "b", "d"] and len(parsed) == 4   # a new file is read


def test_the_stock_bar_folders_are_listed_once_for_a_closed_day(tmp_path, monkeypatch):
    base = tmp_path / "market_minds" / "bars_1m"
    for name in ("RELIANCE", "TCS", "INFY"):
        for day in (YESTERDAY, TODAY):
            (base / f"symbol={name}" / f"date={day}").mkdir(parents=True)
    listed = []
    real = os.scandir
    monkeypatch.setattr(st.os, "scandir", lambda *a, **k: listed.append(a) or real(*a, **k))
    first = st.stock_bars(tmp_path, TODAY, YESTERDAY)
    second = st.stock_bars(tmp_path, TODAY, YESTERDAY)
    assert first == second == {"day": TODAY, "have": 3, "usual": 3, "previous": YESTERDAY}
    assert len(listed) == 1                                           # old code: a listing of every stock folder a build
    st._BARS_KEPT.clear()
    assert st.stock_bars(tmp_path, TODAY, YESTERDAY) == first and len(listed) == 2


def test_the_collector_is_asked_beside_the_store_reads_not_before_them(store, monkeypatch):
    """A slow collector /health (its bound is 3 s) used to be waited out first and the store and file reads came after it, so
    their times added. The stand-in below can only answer once the build has started reading the lane log."""
    import threading
    from ideas import data_collection
    reading = threading.Event()
    seen = {}

    def engine():
        seen["overlapped"] = reading.wait(timeout=5.0)    # old code: nothing has started reading yet, so this waits it out
        return None, "stub"
    real = st.lane_session

    def lane_session(*args):
        reading.set()
        return real(*args)
    _log(store, "t1", "ALERTED", TODAY, 1)
    monkeypatch.setattr(data_collection, "_engine_health", engine)
    monkeypatch.setattr(st, "lane_session", lane_session)
    body = st.collect(store, datetime(2026, 11, 19, 11, 0, tzinfo=IST))   # in session: still waited for (T-4260)
    assert seen["overlapped"] is True and body["lane"]["candidates"] == 1
