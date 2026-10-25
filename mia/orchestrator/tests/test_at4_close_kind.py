"""T-1038 (approve-to-track AT-4): a closed tracked trade records how it ended, derived from the idea's events against
the position's closed_at; UNKNOWN when data is missing, never guessed. SIMULATED positions, no Kite."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, time, timedelta

import pytest

from orchestrator.ideas import monitor
from orchestrator.ideas.persistence_migrations import ensure_persistence_schema
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore

DAY = date(2026, 10, 5)
GRACE = timedelta(minutes=15)


def at(hm: str) -> str:
    return datetime.combine(DAY, time.fromisoformat(hm), IST).isoformat()


def idea(*events: tuple[str, str]) -> dict:
    return {"idea_id": "i1", "targets": [11.0, 12.0, 13.0], "events": [{"type": t, "at": at(hm)} for t, hm in events]}


LINK = {"link_id": "l1", "idea_id": "i1", "entered_at": at("10:05")}
ENTRY = ("IDEA", "10:00")


@pytest.mark.parametrize("events, closed, want", [
    ((ENTRY, ("STOP_HIT", "10:40")), "10:45", "PLAN_STOP"),
    ((ENTRY, ("TRAILING_STOP_HIT", "10:40")), "10:45", "PLAN_STOP"),   # T-1911: a trailed stop is a plan stop too
    ((ENTRY, ("TARGET_1_HIT", "10:20"), ("TARGET_3_HIT", "11:00")), "11:02", "PLAN_TARGET"),
    ((ENTRY, ("TIME_EXIT", "15:10")), "15:12", "PLAN_TIME"),
    ((ENTRY, ("EXPIRY_EXIT", "15:20")), "15:21", "PLAN_TIME"),
    ((ENTRY, ("TARGET_1_HIT", "10:20")), "10:30", "EARLY_EXIT"),        # T1 is not the plan's end
    ((ENTRY, ("STOP_HIT", "11:00")), "10:30", "EARLY_EXIT"),            # sold before the stop hit
    ((ENTRY, ("STOP_HIT", "10:40")), "13:00", "AFTER_PLAN_END"),        # held long after the stop
    ((ENTRY, ("STOP_HIT", "09:50")), "10:30", "UNKNOWN"),               # plan ended before this entry
])
def test_the_close_kind_follows_the_plan_events(events, closed, want):
    assert monitor.close_kind(LINK, idea(*events), {"closed_at": at(closed)}, GRACE) == want


@pytest.mark.parametrize("link, the_idea, position", [
    (LINK, idea(ENTRY, ("STOP_HIT", "10:40")), None),                         # position no longer listed
    (LINK, idea(ENTRY, ("STOP_HIT", "10:40")), {"closed_at": None}),          # no close time
    (LINK, None, {"closed_at": at("10:45")}),                                 # idea missing
    ({**LINK, "entered_at": None}, idea(ENTRY), {"closed_at": at("10:45")}),  # no entry time
])
def test_missing_data_is_unknown_never_guessed(link, the_idea, position):
    assert monitor.close_kind(link, the_idea, position, GRACE) == "UNKNOWN"


def test_closing_a_link_stores_its_close_kind_and_the_column_migrates_on_an_old_table(tmp_path):
    path = tmp_path / "o.sqlite3"
    with sqlite3.connect(path) as conn:   # an idea_position_links table from before T-1038 (AUTO_ALERT already in)
        conn.execute("CREATE TABLE idea_position_links (link_id TEXT PRIMARY KEY, link_basis TEXT CHECK (link_basis IN"
                     " ('AUTO_SYMBOL','MANUAL','AUTO_ALERT') OR link_basis IS NULL), history_json TEXT)")
    ensure_persistence_schema(path)
    with sqlite3.connect(path) as conn:
        assert "close_kind" in {r[1] for r in conn.execute("PRAGMA table_info(idea_position_links)")}

    store = IdeaStore(tmp_path / "new.sqlite3", "LIVE")
    store.initialize()
    contract = {"tradingsymbol": "X26OCT100CE", "instrument_token": 7, "exchange": "NFO", "underlying": "X"}
    item = {"event_id": "e1", "category": "OPTION_IDEA", "payload": {"idea_id": "i1", "event_type": "IDEA"}}
    link = store.create_link(item, {"contract": contract}, at("10:00"), at("15:40"), DAY.isoformat())
    store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="AUTO_SYMBOL",
                          position_id="p1", at=at("10:05"), reason="test")
    store.ideas_by_id = lambda ids: {"i1": idea(ENTRY, ("STOP_HIT", "10:40"))}
    closed = {"id": "p1", "status": "CLOSED", "closed_at": at("10:42")}
    assert monitor.close_links(store, {"p1": closed}, datetime.fromisoformat(at("10:43")),
                               {"close_kind_grace": GRACE}) == [link["link_id"]]
    assert store.link(link["link_id"])["close_kind"] == "PLAN_STOP"
