"""T-498 (audit K5, K7): an option position's level inputs reprice its levels from the stored inputs alone, and idea
history is append-only in the database (triggers, as decision_evidence). SIMULATED values only."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime

import pytest

import market_rates
import shared.session
from ideas.ideas.lifecycle import open_idea
from ideas.ideas.option_levels import atr_levels, level_inputs, levels_from_inputs
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_schema import APPEND_ONLY_MESSAGE

LEVELS = load_params()["option_levels"]
CONTRACT = Contract("X26OCT105CE", 105, "X", date(2026, 10, 27), 105.0, "CE", 100)
AT = datetime(2026, 9, 30, 10, 6, tzinfo=IST)


# ── K5: level inputs ──────────────────────────────────────────────────────────────────────────────────────────────
def test_the_inputs_hold_everything_the_levels_were_priced_from():
    inputs = level_inputs(5.1, 100.6, CONTRACT, AT, 4.0, LEVELS)
    assert inputs["atr"] == 4.0 and inputs["strike"] == 105.0 and inputs["option_type"] == "CE"
    assert inputs["entry"] == 5.1 and inputs["spot"] == 100.6 and inputs["expiry"] == "2026-10-27"
    assert inputs["stop_atr"] == LEVELS["stop_atr"] and inputs["targets_r"] == LEVELS["targets_r"]
    assert inputs["years"] > 0 and inputs["risk_free_rate"] > 0
    assert levels_from_inputs(inputs) == atr_levels(5.1, 100.6, CONTRACT, AT, 4.0, LEVELS)


def test_stored_inputs_reprice_after_rates_and_schedule_change(monkeypatch):
    inputs = level_inputs(5.1, 100.6, CONTRACT, AT, 4.0, LEVELS)
    before = levels_from_inputs(inputs)
    monkeypatch.setattr(market_rates, "risk_free_rate", lambda *a, **k: 0.99)

    def no_schedule(*_a, **_k):
        raise shared.session.ScheduleError("schedule gone")
    monkeypatch.setattr(shared.session, "option_expiry_at", no_schedule)
    assert before is not None and levels_from_inputs(inputs) == before
    assert atr_levels(5.1, 100.6, CONTRACT, AT, 4.0, LEVELS) is None   # the live path fails closed without the schedule


# ── K7: idea history append-only ───────────────────────────────────────────────────────────────────────────────
def _live_with_event(tmp_path):
    path = tmp_path / "orchestrator.sqlite3"
    IdeaStore(path, "LIVE").initialize()
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                 " VALUES ('e1','i1','LIVE','IDEA','2026-10-09T10:06:00+05:30',5.1,'{\"stop\":4.2}','m')")
    conn.commit()
    return conn


@pytest.mark.parametrize("sql", [
    "UPDATE idea_events SET detail_json='{\"stop\":3.0}' WHERE event_id='e1'",
    "UPDATE idea_events SET price=9.9 WHERE event_id='e1'",
    "UPDATE idea_events SET at='2026-10-10T10:06:00+05:30' WHERE event_id='e1'",
    "DELETE FROM idea_events WHERE event_id='e1'",
    "INSERT OR REPLACE INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
    " VALUES ('e1','i1','LIVE','IDEA','2026-10-09T10:06:00+05:30',7.0,'{}','rewritten')",
])
def test_a_stored_live_event_cannot_be_rewritten_or_removed(tmp_path, sql):
    conn = _live_with_event(tmp_path)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute(sql)
    assert conn.execute("SELECT price, detail_json, message FROM idea_events").fetchall() == [
        (5.1, '{"stop":4.2}', "m")]
    conn.close()


def test_annotations_are_set_once_and_new_events_still_append(tmp_path):
    conn = _live_with_event(tmp_path)
    conn.execute("UPDATE idea_events SET void_reason='premature expiry (RC5)' WHERE event_id='e1'")   # from NULL: ok
    conn.execute("UPDATE idea_events SET provenance='REPLAYED_INTO_LIVE' WHERE event_id='e1'")
    for sql in ("UPDATE idea_events SET void_reason='other' WHERE event_id='e1'",
                "UPDATE idea_events SET provenance=NULL WHERE event_id='e1'"):
        with pytest.raises(sqlite3.IntegrityError, match=APPEND_ONLY_MESSAGE.split(" (")[0]):
            conn.execute(sql)
    conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                 " VALUES ('e2','i1','LIVE','ACTIVATED','2026-10-09T10:21:00+05:30',5.1,'{}','m')")
    assert conn.execute("SELECT count(*) FROM idea_events").fetchone()[0] == 2
    conn.close()


def test_replay_rows_stay_clearable(tmp_path):
    idea = open_idea(idea_id="r1", kind="OPTION", symbol="X", side="BUY", family="F", horizon="OPTION", entry=5.1,
                     entry_at=AT, stop=4.2, targets=[6.0, 7.0, 8.0], reasons=["r"], opened_session=AT.date(),
                     contract={"label": "X OCT 105 CE", "tradingsymbol": "X26OCT105CE", "instrument_token": 105,
                               "expiry_display": "27 Oct 2026", "strike_display": "105",
                               "option_type": "CE", "lot_size": 100}, underlying_invalidation=99.0)
    path = tmp_path / "replay.sqlite3"
    store = IdeaStore(path, "REPLAY")
    store.initialize()
    store.save_ideas([idea])
    store.clear_replay({idea.family})
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM idea_events").fetchone()[0] == 0
