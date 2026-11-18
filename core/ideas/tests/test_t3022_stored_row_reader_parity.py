"""T-3022: the backtest jobs read stored ideas through shared.contracts.idea_store_read instead of running the ideas
service's IdeaStore in their own process. Replay = live parity: on a store the owner initialised, the reader returns the
same ideas, in the same order, as IdeaStore.ideas(session=..., events="none") (quarantined ideas left out), and the same
last event time as the store's own events (voided events skipped); the terminal statuses have one home."""
from __future__ import annotations

import json

from ideas.ideas import store_schema as store_mod
from ideas.ideas.store import IdeaStore
from shared.contracts import idea_store_read as reader


def _store(tmp_path):
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    rows = [("a", "2026-11-13", "2026-11-13T09:20:00+05:30"), ("b", "2026-11-13", "2026-11-13T10:05:00+05:30"),
            ("c", "2026-11-13", "2026-11-13T10:05:00+05:30"), ("q", "2026-11-13", "2026-11-13T11:00:00+05:30"),
            ("old", "2026-11-12", "2026-11-12T09:30:00+05:30")]
    with store.connect() as conn:
        for idea_id, session, entry_at in rows:
            payload = {"idea_id": idea_id, "opened_session": session, "status": "ACTIVE", "symbol": "NIFTY",
                       "contract": {"tradingsymbol": f"NIFTY{idea_id}CE", "instrument_token": 1,
                                    "display_name": f"NIFTY {idea_id} CE"}}
            conn.execute("INSERT INTO ideas (idea_id, mode, status, opened_session, entry_at, updated_at, payload_json)"
                         " VALUES (?, 'LIVE', 'ACTIVE', ?, ?, ?, ?)", (idea_id, session, entry_at, entry_at,
                                                                      json.dumps(payload)))
            for n, (at, void) in enumerate([(entry_at, None), ("2026-11-13T12:00:00+05:30", None),
                                            ("2026-11-13T15:00:00+05:30", "replayed")]):
                conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, detail_json, message,"
                             " void_reason) VALUES (?, ?, 'LIVE', 'NEW_IDEA', ?, '{}', '', ?)",
                             (f"{idea_id}-{n}", idea_id, at, void))
        conn.execute("INSERT INTO idea_quarantine VALUES ('q', 'REPLAYED_INTO_LIVE', 'test', '2026-11-13T12:00:00')")
    return store


def test_session_ideas_match_the_owner_read(tmp_path):
    store = _store(tmp_path)
    owner = store.ideas(session="2026-11-13", limit=100000, events="none")
    for idea in owner:   # read-time additions of the owner's read model (no event list asked; the evening-list mark)
        idea.pop("events", None)
        idea.pop("on_list", None)
    assert [i["idea_id"] for i in owner] == ["b", "c", "a"]   # newest entry first, quarantined q left out
    assert reader.session_ideas(store.database_path, "2026-11-13") == owner


def test_last_event_skips_voided_events_like_the_owner(tmp_path):
    store = _store(tmp_path)
    owner = {i["idea_id"]: i["events"][-1]["at"] for i in store.ideas(session="2026-11-13", events="compact")}
    assert reader.last_event_at(store.database_path, list(owner)) == owner
    assert set(owner.values()) == {"2026-11-13T12:00:00+05:30"}   # the voided 15:00 event is not the last


def test_a_never_initialised_database_reads_as_nothing_stored(tmp_path):
    import sqlite3
    db = tmp_path / "empty.sqlite3"
    sqlite3.connect(db).close()
    assert reader.session_ideas(db, "2026-11-13") == [] and reader.last_event_at(db, ["a"]) == {}


def test_terminal_statuses_have_one_home():
    assert store_mod.IDEA_TERMINAL_STATUS is reader.IDEA_TERMINAL_STATUS
    assert reader.IDEA_TERMINAL_STATUS == {"CLOSED", "EXPIRED", "CANCELLED", "WITHDRAWN"}
