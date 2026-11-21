"""T-4260 (live 20-21 Nov 2026: System > Strategies part build_ms 4,300-7,900 against an expected 3,000; the collector rests by
design off-session, its host name does not answer and the name lookup alone waits 4-8 s before the 3 s bound of the read
applies). Off-session the part must never wait for the collector: it is not asked while the rest cycle says it rests, and
otherwise the last answer is served while ONE background ask replaces it. The tests count the asks and the SQL reads on a
copy (a temporary store, never a live file); SIMULATED rows, fixed clock. The old code asked and waited on every build."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from ideas import data_collection
from ideas.ideas.store import IdeaStore
from ideas.system_view import strategies as st
from shared import collector_state

IST = timezone(timedelta(hours=5, minutes=30))
AFTER_CLOSE = datetime(2026, 11, 19, 19, 0, tzinfo=IST)     # Thursday evening: closed
IN_SESSION = datetime(2026, 11, 19, 11, 0, tzinfo=IST)
TODAY = "2026-11-19"


def _clear():
    for kept in (st._HISTORY_KEPT, st._ROWS_KEPT, st._ALERTS_KEPT, st._REGISTRY_KEPT, st._BARS_KEPT):
        kept.clear()
    st._ENGINE_KEPT.update(at=None, engine=None, error=None, flight=False)


@pytest.fixture(autouse=True)
def _fresh():
    _clear()
    yield
    _clear()


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    at = datetime(2026, 11, 19, 9, 31, tzinfo=IST).isoformat()
    with s.connect() as conn:
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, level, bar_close_at, fired_at, delay_s, work_s, tradingsymbol, quote_json,"
                     " levels_json, idea_id, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("LIVE", TODAY, "t1", "ALERTED", None, "", "watchlist", "WATCH", "NIFTY", "CE", None, at, at, 1.0, 0.1,
                      None, json.dumps({"audit": {"scenario": None, "regime": {"state": "uptrend"}}}), "{}", None, None))
    return s


def _asks(monkeypatch, answer=(None, "stub")):
    asked = []
    monkeypatch.setattr(data_collection, "_engine_health", lambda: asked.append(1) or answer)
    return asked


def test_a_collector_the_rest_cycle_says_rests_is_never_asked_and_the_part_says_so_at_once(store, monkeypatch):
    asked = _asks(monkeypatch)
    monkeypatch.setattr(collector_state, "resting", lambda *a, **k: True)
    bodies = [st.collect(store, AFTER_CLOSE) for _ in range(3)]
    assert asked == []                                              # old code: three asks, each up to the read's bound
    assert bodies[0]["freshness"]["word"] == "Market closed"
    assert bodies[2]["lane"]["candidates"] == 1                     # the rest of the part is built as ever


def test_a_collector_that_hangs_off_session_is_not_waited_for_and_is_asked_once_at_a_time(store, monkeypatch):
    monkeypatch.setattr(collector_state, "resting", lambda *a, **k: False)
    release, started, finished = threading.Event(), threading.Event(), []

    def hang():
        started.set()
        release.wait(timeout=5.0)     # old code: this wait is the build's wait
        finished.append(1)
        return None, "ConnectTimeout"
    monkeypatch.setattr(data_collection, "_engine_health", hang)
    try:
        first = st.collect(store, AFTER_CLOSE)
        assert finished == []                                       # the build returned while the ask was still out
        assert first["freshness"]["word"] == "Market closed"
        assert first["collector"]["word"] == "Being read"           # not "Resting": nobody has said so yet
        assert started.wait(timeout=5.0)
        second = st.collect(store, AFTER_CLOSE)                     # still out: no second ask
        assert second["lane"]["candidates"] == 1 and finished == []
        assert st._ENGINE_KEPT["flight"] is True
    finally:
        release.set()


def test_once_the_background_ask_found_no_collector_the_part_says_resting(store, monkeypatch):
    monkeypatch.setattr(collector_state, "resting", lambda *a, **k: False)
    monkeypatch.setattr(data_collection, "_engine_health", lambda: (None, "ConnectError"))
    st._engine_refresh()                                            # the background ask has come back: no collector answered
    body = st.collect(store, AFTER_CLOSE)
    assert body["collector"]["word"] == "Resting" and "not answering while the market is closed" in body["collector"]["text"]


def test_the_last_answer_is_served_and_a_failed_ask_drops_it_never_keeping_an_old_body(monkeypatch):
    schedule = object()
    monkeypatch.setattr(collector_state, "resting", lambda *a, **k: False)
    body = {"status": "OK"}
    monkeypatch.setattr(data_collection, "_engine_health", lambda: (body, None))
    st._engine_refresh()
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    assert st.engine_off_session(AFTER_CLOSE, schedule) == (body, None) and started == []   # fresh: served, no new ask
    monkeypatch.setattr(st, "ENGINE_REREAD_OFF_SESSION_S", 0.0)
    assert st.engine_off_session(AFTER_CLOSE, schedule) == (body, None) and started == ["strategies-collector"]
    assert st._ENGINE_KEPT["flight"] is True
    monkeypatch.setattr(data_collection, "_engine_health", lambda: (None, "ConnectError"))
    st._engine_refresh()                                            # the collector went away: its old body is gone
    assert st.engine_off_session(AFTER_CLOSE, schedule) == (None, "ConnectError")


def test_in_session_the_collector_is_still_asked_and_waited_for(store, monkeypatch):
    asked = _asks(monkeypatch)
    body = st.collect(store, IN_SESSION)
    assert asked == [1]
    assert body["collector"]["status"] == "unavailable"             # in session an unanswering collector is an error


def test_a_warm_off_session_build_reads_only_what_can_have_changed(store, monkeypatch):
    asked = _asks(monkeypatch)
    monkeypatch.setattr(collector_state, "resting", lambda *a, **k: True)
    st.collect(store, AFTER_CLOSE)
    sql = []
    real = store.connect

    @contextmanager
    def counted():
        with real() as conn:
            conn.set_trace_callback(sql.append)
            yield conn
    store.connect = counted
    st.collect(store, AFTER_CLOSE)
    assert asked == []
    assert not any("GROUP BY session" in q for q in sql)            # the earlier sessions' counts are kept
    assert len(sql) <= 8, sql                                       # the session lookup, the new log rows, the open ideas
