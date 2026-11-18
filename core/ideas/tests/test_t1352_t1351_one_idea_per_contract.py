"""T-1351 (re-entry after a stop the same day), from the live engine review of 22 Oct 2026. Every idea, contract and
price here is SIMULATED; no Kite, no network, no orders.

T-1351: HDFCBANK 690 PE stopped 10:37 (entry 15.2, stop 12.6); a new idea 12:53, activated 13:26, said nothing about it.
Now the new idea carries the fact (entry evidence, inbox title and message, the idea read, a review flaw tag). Nothing
is suppressed: changes to alert rules are approve-first.
Each test fails on the code before the change."""
from __future__ import annotations

import pytest

from ideas import ai_validation, alert_review
from ideas import alert_review_tags
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_schema import REENTRY_KEY
from ideas.tests.test_monitor_links import at, make_idea
from ideas.tests.test_t1315_contract_owner import _inbox_types, _pass


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_validation, "submit_idea", lambda *a, **k: None)
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _pe(idea, strike: str = "210"):
    idea.contract = {**idea.contract, "option_type": "PE", "tradingsymbol": f"SWIGGYSIM26NOV{strike}PE",
                     "label": f"SWIGGYSIM {strike} PE"}
    return idea




# ── T-1351: re-entry after a stop the same day ─────────────────────────────────────────────────────────────────────

def _hdfc(idea_id: str, when: str, entry: float):
    idea = _pe(make_idea(idea_id, "HDFCSIM26NOV690PE", 9700, when), "690")
    idea.contract = {**idea.contract, "tradingsymbol": "HDFCSIM26NOV690PE", "label": "HDFCSIM 690 PE"}
    idea.events.clear()
    idea.emit("IDEA", at(when), entry, horizon="OPTION", stop=round(entry * 0.83, 2), targets=[entry + 2, entry + 4],
              reasons=["SIMULATED"], underlying_invalidation=None, score=None, condition="above", cycle=1)
    return idea


def test_reentry_after_stop_is_labelled_and_linked_never_suppressed(store):
    first = _hdfc("h-1", "09:56", 15.2)
    first.emit("ACTIVATED", at("10:04"), 15.2, stop=12.6, targets=[17.2, 19.2])
    first.status = "CLOSED"
    first.emit("STOP_HIT", at("10:37"), 12.6, return_pct=-17.1, targets_hit=0)
    _pass(store, first)
    second = _hdfc("h-2", "12:53", 16.15)
    _pass(store, second)
    second.emit("ACTIVATED", at("13:26"), 16.15, stop=13.4, targets=[18.15, 20.15])
    _pass(store, second)
    assert _inbox_types(store, "h-2") == ["ACTIVATED", "IDEA"]      # shown as before: a label, not a block
    rows = [r for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], limit=50)
            if r["payload"].get("idea_id") == "h-2"]
    label = "RE-ENTRY after stop at 10:37 (₹260 loss per lot on the first)"   # (12.6 - 15.2) x lot 100
    for row in rows:                                                  # old: nothing said it followed a stop
        assert "RE-ENTRY after stop 10:37" in row["title"]
        assert row["message"].splitlines()[0] == label
        assert row["payload"][REENTRY_KEY]["idea_id"] == "h-1"
    idea = store.idea("h-2")
    fact = idea[REENTRY_KEY]
    assert (fact["idea_id"], fact["stop_hhmm"], fact["entry"], fact["exit"], fact["rupees_per_lot"]) == (
        "h-1", "10:37", 15.2, 12.6, -260.0)
    assert all(e["detail"]["evidence"][REENTRY_KEY]["idea_id"] == "h-1" for e in idea["events"])
    assert REENTRY_KEY not in store.idea("h-1")                      # the first idea is not a re-entry


def test_reentry_after_stop_absent_when_the_first_idea_hit_a_target_or_is_still_open(store):
    first = _hdfc("h-3", "09:56", 15.2)
    first.emit("ACTIVATED", at("10:04"), 15.2, stop=12.6, targets=[17.2, 19.2])
    first.status = "CLOSED"
    first.emit("TARGET_HIT", at("10:37"), 19.2, return_pct=26.3, targets_hit=2)
    _pass(store, first)
    second = _hdfc("h-4", "12:53", 16.15)
    _pass(store, second)
    idea = store.idea("h-4")
    assert REENTRY_KEY not in idea
    assert idea["events"][0]["detail"]["evidence"][REENTRY_KEY] is None   # checked at detection: none found
    assert "RE-ENTRY" not in next(r["title"] for r in store.inbox.select(statuses=["PENDING_APPROVAL"], limit=50)
                                  if r["payload"].get("idea_id") == "h-4")


def _found(*ideas):
    events, payloads = {}, {}
    for idea_id, kind, side, symbol, option_type, evs in ideas:
        payloads[idea_id] = {"symbol": symbol, "kind": kind, "side": side, "contract": {"option_type": option_type}}
        events[idea_id] = [{"event_id": f"{idea_id}-{n}", "type": t, "at": a, "price": p, "detail": {}}
                           for n, (t, a, p) in enumerate(evs)]
    return {"ids": set(payloads), "events": events, "payloads": payloads}


def test_reentry_after_stop_flaw_tag():
    found = _found(
        ("h-1", "OPTION", "BUY", "HDFCBANK", "PE", [("IDEA", "2026-10-22T09:56:00+05:30", 15.2),
                                                    ("ACTIVATED", "2026-10-22T10:04:00+05:30", 15.2),
                                                    ("STOP_HIT", "2026-10-22T10:37:00+05:30", 12.6)]),
        ("h-2", "OPTION", "BUY", "HDFCBANK", "PE", [("IDEA", "2026-10-22T12:53:00+05:30", 16.15),
                                                    ("ACTIVATED", "2026-10-22T13:26:00+05:30", 16.15)]),
        ("h-ce", "OPTION", "BUY", "HDFCBANK", "CE", [("IDEA", "2026-10-22T13:00:00+05:30", 9.0)]))
    out = alert_review.reentries(found)
    assert out["h-2"]["earlier_stopped"] == "h-1" and out["h-2"]["stop_at"] == "10:37"
    assert out["h-1"] == {} and out["h-ce"] == {}
    ev = {"reentry": out["h-2"]}
    assert alert_review_tags.tag_reentry(ev, None, {})["status"] == alert_review_tags.TAGGED
    assert alert_review_tags.tag_reentry({"reentry": {}}, None, {})["status"] == alert_review_tags.CLEAR
    assert alert_review_tags.tag_reentry({"reentry": None}, None, {})["status"] == alert_review_tags.UNAVAILABLE
    assert "REENTRY_AFTER_STOP" in alert_review_tags.TAG_ORDER and alert_review.TAG_DEFINITIONS == "flaw_tags/2"
