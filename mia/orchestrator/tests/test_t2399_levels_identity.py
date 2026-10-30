"""T-2399 (P1, live 30 Oct 09:45-10:50): an idea's entry and stop changed after its card was sent, with no notice
(ETERNAL 345 CE card "buy above 14.75, stop 11.95" activated at 9.00; SWIGGY 175 PE 7.90 / 5.85 -> 5.55; ICICIBANK
1400 CE 28.40 / 22.60 -> 23.05). Root cause: an entry event id is idea + stage + bar time without its price
(lifecycle.event_id_for) and IdeaStore.history_check compared ids only, so a re-run over a revised premium bar that
derived other levels was accepted as the same history and the activation used levels the trader never saw.
Ideas, contracts, prices and times are SIMULATED (fixed clock via ``at``); no Kite, no network, no orders. The
two-run tests fail on the code before the change."""
from __future__ import annotations

from orchestrator.ideas.messages import LEVELS_CORRECTED_EVENT
from orchestrator.ideas.store import IdeaStore, card_levels, pass_levels
from orchestrator.tests.test_monitor_links import at
from orchestrator.tests.test_t2014_side_cap_and_direction import _config, _option, _save, store  # noqa: F401

CARD = {"entry": 14.75, "stop": 11.95, "targets": [17.5, 19.25, 21.0]}       # the card the trader was sent
REVISED = {"entry": 9.0, "stop": 7.2, "targets": [10.6, 11.4, 12.3]}         # a re-run over a revised premium bucket


def _eternal(levels: dict, activated: str | None = None):
    idea = _option(1, side="CE", when="09:40")
    idea.events.clear()
    idea.entry, idea.stop, idea.targets = levels["entry"], levels["stop"], list(levels["targets"])
    idea.emit("IDEA", at("09:40"), levels["entry"], horizon="OPTION", stop=levels["stop"],
              targets=list(levels["targets"]), reasons=["SIMULATED"], underlying_invalidation=None, score=None,
              condition="above", cycle=1)
    if activated:
        idea.status = "ACTIVE"
        idea.emit("ACTIVATED", at(activated), levels["entry"], stop=levels["stop"], targets=list(levels["targets"]))
    return idea


def _rows(store) -> list[dict]:
    return store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY", "LAPSED", "HELD_BACKTEST"], limit=500)


def test_a_rerun_with_other_levels_never_activates_silently(store, monkeypatch):
    _config(monkeypatch)
    first = _eternal(CARD)
    _save(store, first, when="09:41")
    [card] = [r for r in _rows(store) if r["payload"]["event_type"] == "IDEA"]
    assert card["status"] == "PENDING_APPROVAL" and card["payload"]["price"] == 14.75
    _save(store, _eternal(REVISED, activated="09:45"), when="09:46")   # same idea id, same IDEA bar time
    assert first.idea_id in store.last_save["conflicts"]               # old: OK, the ACTIVATED at 9.00 appended
    rows = _rows(store)
    assert not [r for r in rows if r["status"] == "PENDING_APPROVAL"]   # old: ACTIVATED at 9.00 approvable
    assert not [r for r in rows if r["payload"]["event_type"] == "ACTIVATED"]
    notice = [r for r in rows if r["payload"]["event_type"] == LEVELS_CORRECTED_EVENT]
    assert len(notice) == 1 and notice[0]["status"] == "ALERT_ONLY"     # visible notice, never approvable
    assert "entry Rs 9.0, stop Rs 7.2" in notice[0]["message"]
    assert next(r for r in rows if r["event_id"] == card["event_id"])["status"] == "LAPSED"
    with store.connect() as conn:
        stored = conn.execute("SELECT price FROM idea_events WHERE event_id=?", (card["event_id"],)).fetchone()
        status = conn.execute("SELECT status FROM ideas WHERE idea_id=?", (first.idea_id,)).fetchone()
    assert stored["price"] == 14.75 and status["status"] == "WITHDRAWN"   # the sent card stays as recorded


def test_a_rerun_with_the_same_levels_extends_the_idea(store, monkeypatch):
    _config(monkeypatch)
    _save(store, _eternal(CARD), when="09:41")
    _save(store, _eternal(CARD, activated="09:45"), when="09:46")
    assert store.last_save["conflicts"] == []
    activated = [r for r in _rows(store) if r["payload"]["event_type"] == "ACTIVATED"]
    assert [r["status"] for r in activated] == ["PENDING_APPROVAL"] and activated[0]["payload"]["price"] == 14.75


def test_history_check_levels_are_part_of_the_identity():
    sent = card_levels(14.75, 11.95, [17.5, 19.25, 21.0])
    prior = {"status": "PENDING", "event_ids": ["idea"], "notice_ids": set(), "levels": {"idea": sent}}
    revised = card_levels(9.0, 7.2, [10.6, 11.4, 12.3])
    assert IdeaStore.history_check(prior, ["idea", "act"], levels={"idea": sent, "act": sent}) == "OK"
    assert IdeaStore.history_check(prior, ["idea", "act"], levels={"idea": revised, "act": revised}) == "CONFLICT"
    # a new entry event whose levels differ from the last card sent is never appended either
    assert IdeaStore.history_check(prior, ["idea", "act"], levels={"idea": sent, "act": revised}) == "CONFLICT"
    assert card_levels(14.75, 11.95, [17.5]) == card_levels(14.750000001, 11.95, (17.5,))


def test_pass_levels_reads_only_entry_events():
    idea = _eternal(CARD, activated="09:45")
    idea.emit("TARGET_HIT", at("09:50"), 17.5, target=1)
    levels = pass_levels(idea)
    assert sorted(e.type for e in idea.events if e.event_id in levels) == ["ACTIVATED", "IDEA"]
    assert set(levels.values()) == {card_levels(14.75, 11.95, [17.5, 19.25, 21.0])}
