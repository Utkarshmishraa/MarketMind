"""T-2127 (from T-2111, owner 28 Oct 2026): the approve route takes only a card the Desk's one take-or-watch rule
(ideas/ideas/desk_action.py) judges TAKE; a WATCH card is refused with its watch_reason, written reason or not.
Old code: a direct POST approved a WATCH row: a blocked card (premium chase) with a written override reason, and a card
whose entry had not triggered with no reason at all, although the Desk showed both as "Watch only - do not trade".
Held cards: test_t1578_held_approval / test_t1357 / test_t1605. SIMULATED cards; no Kite, no network, no orders."""
from __future__ import annotations

from ideas.ideas import desk_action
from ideas.tests.test_t362_fail_closed import OVERRIDE, STATE, app, verify, leg, seed  # noqa: F401


def test_a_take_card_approves(app):   # noqa: F811
    client, store, _ = app
    seed(store, "take")
    assert desk_action.verdict(client.get("/api/ideas/inbox/take", params={"fresh": "true"}).json()["item"],
                               "items")["desk_action"] == desk_action.TAKE
    r = verify(client, "take")
    assert r.status_code == 200, r.text
    assert store.inbox.get("take")["status"] == "PENDING_APPROVAL"   # owner 5 Nov: verified, nothing to approve


def test_a_blocked_card_is_refused_with_its_watch_reason_even_with_a_written_reason(app):   # noqa: F811
    client, store, _ = app
    STATE["legs"]["NIFTY"] = leg("NIFTY26O1325000CE", 109.0, 111.0, 109.5)   # premium chase: risk gate BLOCK
    seed(store, "blocked")
    for body in (None, OVERRIDE):
        r = verify(client, "blocked", body)
        assert r.status_code == 409, r.text
        # T-2690: the premium chase names itself ("Premium already ran: alert price X, now Y (+z%)")
        assert r.json()["detail"].startswith("Not approvable: Watch only - do not trade: Premium already ran"), r.text
    assert store.inbox.get("blocked")["status"] == "PENDING_APPROVAL"


def test_a_card_whose_entry_has_not_triggered_is_refused(app):   # noqa: F811
    client, store, _ = app
    STATE["legs"]["NIFTY"] = leg("NIFTY26O1325000CE", 95.0, 95.5, 95.5)   # 4.5 % under the entry 100: gate PASS
    seed(store, "early")
    r = verify(client, "early")
    assert r.status_code == 409, r.text
    assert "Watch only - do not trade: Entry not triggered: wait for 100.00" in r.json()["detail"]
    assert store.inbox.get("early")["status"] == "PENDING_APPROVAL"
