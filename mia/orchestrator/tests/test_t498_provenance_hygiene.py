"""T-498 (audit K5, K7): staged level inputs stored per event (a card's levels replay from the database alone) and
idea history append-only in the database (triggers, as decision_evidence). SIMULATED values only."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime

import pytest

import market_rates
import market_schedule
from orchestrator.ideas import staged
from orchestrator.ideas.series import IST
from orchestrator.ideas.staged import levels_from_inputs, staged_defaults
from orchestrator.ideas.store import APPEND_ONLY_MESSAGE, IdeaStore
from orchestrator.tests.test_staged_alerts import scenario

LADDER = {"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62, "10:20": 5.6, "11:00": 7.5}


def _stored_details(path, idea_id: str) -> dict[str, dict]:
    with sqlite3.connect(path) as conn:
        return {kind: json.loads(detail) for kind, detail in conn.execute(
            "SELECT type, detail_json FROM idea_events WHERE idea_id=? ORDER BY rowid", (idea_id,))}


# ── K5: staged level inputs per event ──────────────────────────────────────────────────────────────────────────
def test_idea_and_activation_events_store_the_inputs_their_levels_were_priced_from():
    idea = scenario(LADDER)[0]
    events = {e.type: e for e in idea.events}
    for kind in ("IDEA", "ACTIVATED"):
        inputs = events[kind].detail["level_inputs"]
        assert inputs["atr"] == 4.0 and inputs["strike"] == 105.0 and inputs["option_type"] == "CE"
        assert inputs["entry"] == 5.1 and inputs["spot"] == 100.6 and inputs["expiry"] == "2026-10-27"
        assert inputs["stop_atr"] == staged_defaults()["stop_atr"] and inputs["tick"] == staged_defaults()["tick"]
        assert inputs["entry_basis"] and inputs["spot_source"] == "underlying close at posting"
        assert inputs["iv"] > 0 and inputs["years"] > 0 and inputs["risk_free_rate"] > 0


def test_a_stored_card_replays_its_levels_from_the_database_after_rates_and_schedule_change(tmp_path, monkeypatch):
    idea = scenario(LADDER)[0]
    path = tmp_path / "replay.sqlite3"
    store = IdeaStore(path, "REPLAY")
    store.initialize()
    store.save_ideas([idea])
    stored = _stored_details(path, idea.idea_id)
    # the world moves on: another rate, and the expiry no longer resolvable; replay must not consult either
    monkeypatch.setattr(market_rates, "risk_free_rate", lambda *a, **k: 0.99)

    def no_schedule(*_a, **_k):
        raise market_schedule.ScheduleError("schedule gone")
    monkeypatch.setattr(market_schedule, "option_expiry_at", no_schedule)
    for kind in ("IDEA", "ACTIVATED"):
        detail = stored[kind]
        stop, targets, iv, invalidation = levels_from_inputs(detail["level_inputs"])
        assert stop == detail["stop"] and list(targets) == detail["targets"]
        assert iv == detail["level_inputs"]["iv"]
    assert stored["IDEA"]["underlying_invalidation"] == invalidation
    contract = staged.Contract("X26OCT105CE", 105, "X", date(2026, 10, 27), 105.0, "CE", 100)
    assert staged.staged_levels(5.1, 100.6, contract, datetime(2026, 9, 30, 10, 6, tzinfo=IST), 4.0,
                                staged_defaults()) is None   # the live path still fails closed without the schedule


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
    idea = scenario(LADDER)[0]
    path = tmp_path / "replay.sqlite3"
    store = IdeaStore(path, "REPLAY")
    store.initialize()
    store.save_ideas([idea])
    store.clear_replay({idea.family})
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM idea_events").fetchone()[0] == 0
