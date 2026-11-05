"""T-2014 owner decision 30 Oct 2026: the same-side cap counts only LIVE ideas. Live 30 Oct 10:03 a NIFTY CE idea was
information only because DIVISLAB / ETERNAL / ICICIBANK CE ideas took the 3 bullish slots at 09:45, two of them already
LAPSED in the inbox, and the cap was decided once per idea (sticky). Now a slot is held only while the idea is live and
its entry card is pending or approved; a held idea is decided again when a slot frees, inside its own card's approval
window; and the Desk says "Information only: 3-per-side limit full" instead of "Plan levels only: no entry yet".
Ideas, contracts and times are SIMULATED (fixed clock via ``at``); no Kite, no network, no orders. Each test fails on
the code before the change."""
from __future__ import annotations

from ideas.ideas import desk_action, direction_arbiter, monitor
from ideas.tests.test_monitor_links import at
from ideas.tests.test_t2014_side_cap_and_direction import _config, _inbox, _option, _save, store  # noqa: F401

LEVELS = {"stop": 8.0, "targets": [11.0, 12.0, 13.0]}


def _activated(n: int, side: str = "CE", posted: str = "09:40", activated: str = "09:45"):
    idea = _option(n, side=side, status="ACTIVE", when=posted)
    idea.emit("ACTIVATED", at(activated), 10.0, **LEVELS)
    return idea


def _card(store, idea_id: str, event_type: str) -> dict:
    return next(r for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY", "LAPSED"], limit=500)
                if r["payload"].get("idea_id") == idea_id and r["payload"]["event_type"] == event_type)


def test_three_ce_ideas_lapsed_by_1016_do_not_cap_a_nifty_ce_idea_at_1020(store, monkeypatch):
    _config(monkeypatch)
    ces = [_activated(n) for n in range(1, 4)]
    _save(store, *ces, when="09:46")
    assert {_card(store, i.idea_id, "ACTIVATED")["status"] for i in ces} == {"PENDING_APPROVAL"}
    lapsed = monitor.sweep(store, now=at("10:16"))   # the real approval-window rule: 30 min after activation
    assert {e for e, _ in lapsed} >= {_card(store, i.idea_id, "ACTIVATED")["event_id"] for i in ces}
    nifty = _option(9, side="CE", when="10:20")
    _save(store, nifty, when="10:21")
    etype, status, title, payload = _inbox(store, nifty.idea_id)[0]
    assert status == "PENDING_APPROVAL" and "SIDE CAP" not in title          # old: ALERT_ONLY (3 ACTIVE ideas counted)
    decided = store.side_cap_now([nifty.idea_id])[nifty.idea_id]
    assert decided["capped"] is False and decided["open_same_side"] == 0


def test_a_held_idea_is_decided_again_when_a_slot_frees(store, monkeypatch):
    _config(monkeypatch)
    ces = [_option(n, side="CE") for n in range(1, 5)]
    _save(store, *ces)
    fourth = ces[3].idea_id
    assert _card(store, fourth, "IDEA")["status"] == "ALERT_ONLY"
    store.inbox.lapse(_card(store, ces[0].idea_id, "IDEA")["event_id"], "simulated lapse")
    # the next pass, no new event; T-2692: inside the 5-min entry-age limit of the 10:05 bar (later: test_t2690)
    _save(store, when="10:09")
    card = _card(store, fourth, "IDEA")
    assert card["status"] == "PENDING_APPROVAL"                               # old: ALERT_ONLY all day (sticky)
    assert "SIDE CAP" not in card["title"]
    fact = card["payload"][direction_arbiter.SIDE_CAP_KEY]
    assert fact["capped"] is False and fact["held_from"]["capped"] is True and "slot freed at 10:09" in fact["label"]
    assert card["history"][-1]["from"] == "ALERT_ONLY" and card["history"][-1]["by"] == "side cap"
    assert card["payload"]["price"] == 10.0 and card["payload"]["detail"]["stop"] == 8.0   # the levels it was shown
    assert store.last_save["side_cap_reopened"] == [fourth]
    assert store.side_cap_now([fourth])[fourth]["capped"] is False
    with store.connect() as conn:                                             # the one alert service judged it again
        decision = conn.execute("SELECT decision FROM alert_refs WHERE producer_ref=?", (card["event_id"],)).fetchone()
    assert decision is not None and decision[0] != "NOT_ALERT"


def test_still_capped_while_three_live_ideas_hold_the_side(store, monkeypatch):
    _config(monkeypatch)
    ces = [_option(n, side="CE") for n in range(1, 5)]
    _save(store, *ces)
    _save(store, when="10:20")
    fourth = ces[3]
    assert _card(store, fourth.idea_id, "IDEA")["status"] == "ALERT_ONLY"
    fourth.status = "ACTIVE"
    fourth.emit("ACTIVATED", at("10:30"), 10.0, **LEVELS)
    _save(store, fourth, when="10:31")
    assert _card(store, fourth.idea_id, "ACTIVATED")["status"] == "ALERT_ONLY"
    assert store.side_cap_now([fourth.idea_id])[fourth.idea_id]["capped"] is True


def test_a_held_card_past_its_window_is_not_reopened(store, monkeypatch):
    _config(monkeypatch)
    ces = [_activated(n, posted="09:45", activated="09:50") for n in range(1, 5)]
    _save(store, *ces, when="09:51")
    fourth = ces[3].idea_id
    assert _card(store, fourth, "ACTIVATED")["status"] == "ALERT_ONLY"
    monitor.sweep(store, now=at("10:40"))                                    # every slot freed, but at 10:40
    _save(store, when="10:40")
    assert _card(store, fourth, "ACTIVATED")["status"] == "ALERT_ONLY"       # its window ended 10:20: never a fresh one
    assert "side_cap_reopened" not in store.last_save


HELD_3 = ("Information only: held back by the same-side limit (3 per side): a risk limit (it cuts the worst day), "
          "not a quality filter")   # T-2914 words


def test_desk_says_information_only_for_a_capped_idea_in_any_lane():
    cap = direction_arbiter.side_cap_fact(True, 3, 3, 1)
    item = {"status": "PENDING_APPROVAL", "payload": {"idea_id": "x", "kind": "OPTION", "event_type": "WATCHLIST"},
            desk_action.SIDE_CAP_NOW: cap}
    out = desk_action.verdict(item, "watch", advisory=True)
    assert out == {"desk_action": "WATCH", "watch_reason": HELD_3,
                   "backtest_advisory": out.get("backtest_advisory")}            # old: "Plan levels only: no entry yet"
    assert desk_action.verdict({**item, "payload": {**item["payload"], "event_type": "IDEA"}}, "items",
                               advisory=True)["watch_reason"] == HELD_3
    unread = {**item, desk_action.SIDE_CAP_NOW: {"capped": True, "unreadable": True}}
    assert desk_action.verdict(unread, "items", advisory=True)["desk_action"] == "WATCH"   # fail closed
    free = {k: v for k, v in item.items() if k != desk_action.SIDE_CAP_NOW}
    assert desk_action.verdict(free, "watch", advisory=True)["watch_reason"] == "Plan levels only: no entry yet"
