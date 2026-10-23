"""T-1491: staged idea events are keyed by idea id + stage name + the stage's bar time, never by list position.

Live 23 Oct 2026 13:27: a re-derivation that dropped the stored APPROACHING notice of ideas that went on to an entry
shifted their positional event ids, and every staged save failed ("event_id already exists"); T-1430 had to re-derive
stored notices exactly as stored. Now a re-derivation with or without the notice keeps every later event's id, and
rows stored before T-1491 (positional ids) keep theirs. Every bar, contract and idea here is SIMULATED; no Kite, no
network, no orders. Each test fails on the code before T-1491."""
from __future__ import annotations

import sqlite3

from orchestrator.ideas import backtest_gate, lifecycle
from orchestrator.ideas.lifecycle import stable_id
from orchestrator.tests.test_t1428_approaching_moves_away import at, broken, ce_ideas, old_rule, store  # noqa: F401

SCREEN = backtest_gate.Screen(False, {})


def stored_rows(live, idea_id: str) -> list[tuple[str, str]]:
    with sqlite3.connect(live.database_path) as conn:
        return conn.execute("SELECT event_id, type FROM idea_events WHERE idea_id=? ORDER BY rowid",
                            (idea_id,)).fetchall()


def with_notice(monkeypatch, end: str = "11:29", now: str = "11:30"):
    with monkeypatch.context() as old:   # the detection before T-1430: a notice at 10:05, then the break (WATCHLIST)
        old_rule(old)
        (idea,) = ce_ideas(broken(end), at(now))
    return idea


def test_stable_event_ids_do_not_depend_on_an_earlier_stage(monkeypatch):
    noticed, plain = with_notice(monkeypatch), ce_ideas(broken(), at("11:30"))[0]
    assert [e.type for e in noticed.events] == ["APPROACHING", "WATCHLIST"]
    assert [e.type for e in plain.events] == ["WATCHLIST"]
    assert noticed.idea_id == plain.idea_id
    assert noticed.events[1].event_id == plain.events[0].event_id        # old: (id, WATCHLIST, 1) vs (id, WATCHLIST, 0)
    assert plain.events[0].event_id != stable_id(plain.idea_id, "WATCHLIST", 0)


def test_stable_event_ids_with_and_without_approaching_save_twice_zero_conflicts(store, monkeypatch):  # noqa: F811
    first = with_notice(monkeypatch, "10:59", "11:00")
    store.save_ideas([first], None, SCREEN, at("11:00"))
    rows = stored_rows(store, first.idea_id)
    assert [t for _, t in rows] == ["APPROACHING", "WATCHLIST"]
    for derive in (lambda: ce_ideas(broken(), at("11:30"))[0], lambda: with_notice(monkeypatch)) * 2:
        store.save_ideas([derive()], None, SCREEN, at("11:30"))
        assert store.last_save["conflicts"] == []                         # old: CONFLICT -> withdrawn + successor
        assert store.last_save["new_events"] == 0
        assert stored_rows(store, first.idea_id) == rows
        assert store.idea(first.idea_id)["status"] == first.status != "WITHDRAWN"


def test_stable_event_ids_rows_stored_with_positional_ids_keep_them(store, monkeypatch):  # noqa: F811
    """Migration: a day stored before T-1491 (positional ids) re-derived by the new code saves with zero conflicts,
    the stored ids unchanged; an event not yet stored gets the new key."""
    with monkeypatch.context() as before:
        before.setattr(lifecycle, "event_id_for", lambda idea_id, family, type_, at_, index, earlier:
                       stable_id(idea_id, type_, index))
        old = with_notice(monkeypatch, "10:59", "11:00")
        store.save_ideas([old], None, SCREEN, at("11:00"))
    rows = stored_rows(store, old.idea_id)
    assert [r[0] for r in rows] == [stable_id(old.idea_id, "APPROACHING", 0), stable_id(old.idea_id, "WATCHLIST", 1)]
    for derive in (lambda: ce_ideas(broken(), at("11:30"))[0], lambda: with_notice(monkeypatch)):
        store.save_ideas([derive()], None, SCREEN, at("11:30"))
        assert store.last_save["conflicts"] == [] and store.last_save["new_events"] == 0
        assert stored_rows(store, old.idea_id) == rows
    adopted = store.adopt_stored(ce_ideas(broken(), at("11:30")))[0]
    assert [e.event_id for e in adopted.events] == [rows[1][0]]         # the stored WATCHLIST id, not the new key


def test_stable_event_ids_a_late_notice_is_never_added(store, monkeypatch):  # noqa: F811
    (plain,) = ce_ideas(broken(), at("11:30"))
    store.save_ideas([plain], None, SCREEN, at("11:30"))
    store.save_ideas([with_notice(monkeypatch)], None, SCREEN, at("11:31"))
    assert store.last_save["conflicts"] == [] and store.last_save["new_events"] == 0
    assert store.last_save["late_notices"] == 1
    assert [t for _, t in stored_rows(store, plain.idea_id)] == ["WATCHLIST"]


def test_stable_event_ids_same_stage_same_bar_twice_are_distinct():
    idea = lifecycle.Idea(idea_id="x", kind="OPTION", symbol="X", side="BUY", family="STAGED_BREAKOUT",
                          horizon="OPTION", entry=1.0, entry_at=at("10:00"), stop=0.5, targets=[2.0], reasons=[],
                          opened_session=at("10:00").date())
    one, two = idea.emit("STOP_TRAILED", at("10:00"), 1.0), idea.emit("STOP_TRAILED", at("10:00"), 1.1)
    assert one.event_id != two.event_id
    other = lifecycle.Idea(**{**idea.__dict__, "family": "BREAKOUT", "events": []})
    assert other.emit("NEW_IDEA", at("10:00"), 1.0).event_id == stable_id("x", "NEW_IDEA", 0)   # other families unchanged
