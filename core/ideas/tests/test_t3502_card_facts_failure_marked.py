"""T-3502 (review 13 Nov 2026): a card's facts that fail to build are logged once and marked on the card.

Old code: card_annotation's _attach_card_facts wrapped card_risk.card_facts in ``except Exception: pass``, so the
card simply lacked its facts and nothing was logged. Now the card carries ``facts_error: {"card_facts": <type>}`` and
one ``card_facts_failed`` WARNING per failed card is logged through shared.observability. The approval verdict is
unchanged (display only). Every row, quote and budget is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import logging

import pytest

from ideas.ideas import card_risk, monitor_cards
from ideas.ideas.display_errors import mark_display_error
from ideas.ideas.router import shared as router_shared
from ideas.tests.test_t566_inbox_diet import seed
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)

INBOX = "/api/ideas/inbox?mode=live&limit=200"


@pytest.fixture
def reads(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    seed(store, lapsed=0, pending=1)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    ages = iter(range(10**6, 10**12, 10**6))
    monkeypatch.setattr(router_shared, "kept_clock", lambda: next(ages))
    return c, store


def _events(caplog, name):
    return [r for r in caplog.records if getattr(r, "log_event", None) == name]


def test_card_facts_that_raise_mark_the_card_and_log_one_event(reads, monkeypatch, caplog):
    c, _store = reads

    async def broken(*_a, **_k):
        raise KeyError("atr")
    monkeypatch.setattr(card_risk, "card_facts", broken)
    with caplog.at_level(logging.WARNING):
        response = c.get(INBOX)
    assert response.status_code == 200
    pending = [i for i in response.json()["items"] if i["status"] == "PENDING_APPROVAL"]
    assert len(pending) == 1
    assert pending[0]["facts_error"] == {"card_facts": "KeyError"}
    events = _events(caplog, "card_facts_failed")
    assert len(events) == 1 and events[0].exc_info[0] is KeyError
    assert events[0].log_fields == {"error_type": "KeyError", "part": "card_facts",
                                    "event_id": pending[0]["event_id"]}


def test_working_card_facts_carry_no_marker(reads, caplog):
    c, _store = reads
    with caplog.at_level(logging.WARNING):
        items = c.get(INBOX).json()["items"]
    assert all("facts_error" not in i for i in items)
    assert not _events(caplog, "card_facts_failed")


def test_a_held_card_whose_levels_cannot_be_read_is_marked_not_skipped(monkeypatch, caplog):
    from ideas.ideas import risk_gate

    def broken(_item, _idea):
        raise ValueError("no levels")
    monkeypatch.setattr(risk_gate, "subject_from_item", broken)
    rows = [{"event_id": "held-1", "payload": {}}]
    with caplog.at_level(logging.WARNING):
        monitor_cards.held_card_rr(rows, risk={"entry": {}})
    assert rows[0]["facts_error"] == {"reward_risk": "ValueError"} and "reward_risk" not in rows[0]
    assert len(_events(caplog, "held_card_rr_failed")) == 1


def test_two_failed_parts_keep_both_markers(caplog):
    item = {"event_id": "e1"}
    with caplog.at_level(logging.WARNING):
        mark_display_error(item, "card_facts", KeyError("x"), "card_facts_failed")
        mark_display_error(item, "reward_risk", TypeError("y"), "card_reward_risk_failed")
    assert item["facts_error"] == {"card_facts": "KeyError", "reward_risk": "TypeError"}
