"""T-2591 (target architecture 03, rule 4): a trade's advice assessment is kept apart from its trade facts, in its own
append-only record (trade_evidence_log, persistence migration 7), one row per change, written by the monitor's worker
pass and linked read-only from the trade (GET /api/ideas/personal/trade-evidence/{position_id}). Before: the SUPPORTED /
CONTRADICTED assessment was computed on every read and never kept. SIMULATED positions, fixed clock; no Kite, no orders.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas.ideas import journal, trade_evidence_log as tel
from ideas.ideas.store import IdeaStore

NOW = datetime(2026, 11, 2, 4, 30, tzinfo=timezone.utc)


def evidence(state, reason="same underlying direction, opened at or after the alert", idea="idea-1"):
    return {"version": "t1186-v1", "association": "INFERRED", "idea_id": idea, "state": state, "reason": reason,
            "checks": {"direction": "SAME", "contract": "SAME_CONTRACT", "timing": "AFTER_ALERT", "regime": None},
            "inputs_hash": "abc", "record": tel.record_url("P1")}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "ideas.db", "LIVE")
    s.initialize()
    journal.ensure_schema(s)
    return s


def test_each_change_of_a_trades_assessment_is_one_row_and_a_repeat_is_none(store):
    assert tel.record(store, [{"position_id": "P1", "evidence": evidence("SUPPORTED")}], NOW) == 1
    assert tel.record(store, [{"position_id": "P1", "evidence": evidence("SUPPORTED")}], NOW + timedelta(minutes=1)) == 0
    later = NOW + timedelta(minutes=5)
    assert tel.record(store, [{"position_id": "P1", "evidence": evidence("INVALIDATED", "the idea's stop broke")},
                              {"position_id": "P2", "evidence": evidence("NO_ALERT", "no system alert", None)},
                              {"position_id": "P3", "evidence": None}], later) == 2
    with store.connect() as conn:
        items = tel.history(conn, "P1")
    assert [(i["state"], i["at"]) for i in items] == [("INVALIDATED", later.isoformat()), ("SUPPORTED", NOW.isoformat())]
    assert items[1]["checks"]["direction"] == "SAME" and items[1]["version"] == "t1186-v1"


def test_the_record_is_append_only_and_a_replay_store_writes_none(store, tmp_path):
    tel.record(store, [{"position_id": "P1", "evidence": evidence("SUPPORTED")}], NOW)
    with store.connect() as conn, pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE trade_evidence_log SET state='CONTRADICTED'")
    replay = IdeaStore(tmp_path / "replay.db", "REPLAY")
    replay.initialize()
    assert tel.record(replay, [{"position_id": "P1", "evidence": evidence("SUPPORTED")}], NOW) == 0


def test_the_trade_links_its_record_read_only(store):
    tel.record(store, [{"position_id": "P1", "evidence": evidence("SUPPORTED")}], NOW)
    app = FastAPI()
    app.include_router(tel.build_router(store))
    body = TestClient(app).get(tel.record_url("P1")).json()
    assert body["read_only"] is True and body["count"] == 1 and body["items"][0]["state"] == "SUPPORTED"
    assert TestClient(app).get(tel.record_url("UNKNOWN")).json()["items"] == []
    assert tel.record_url("P1") == "/api/ideas/personal/trade-evidence/P1"


def test_the_monitor_row_carries_the_link_and_the_worker_pass_writes_it():
    """The monitor build links each open trade's assessment to its record and only the worker pass (writes) records."""
    from pathlib import Path
    source = Path(tel.__file__).with_name("monitor_positions.py").read_text(encoding="utf-8")   # 17 Nov: monitor split
    assert '"record": trade_evidence_log.record_url(position["id"])' in source
    hook = source[source.index("if writes:   # T-1471"):]
    assert "trade_evidence_log.record(store, active, now)" in hook[:600]
