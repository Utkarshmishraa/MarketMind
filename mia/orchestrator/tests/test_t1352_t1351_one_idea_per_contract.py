"""T-1352 (one live idea per contract across lanes) and T-1351 (re-entry after a stop the same day), from the live
engine review of 22 Oct 2026. Every idea, contract and price here is SIMULATED; no Kite, no network, no orders.

T-1352: idea_notify_log had 21 duplicate_option rows: the intraday lane created NEW_IDEA ideas on contracts the staged
lane already held (SWIGGY / KEI / MAXHEALTH / BHEL PE) and the staged lane posted RADICO 4200 PE four times. The
duplicates were created, tracked and listed; only their alert was silenced. Now the idea store at creation is the one
owner: a later idea on a contract whose live idea already reached the inbox is recorded on that idea, never created.

T-1351: HDFCBANK 690 PE stopped 10:37 (entry 15.2, stop 12.6); a new idea 12:53, activated 13:26, said nothing about it.
Now the new idea carries the fact (entry evidence, inbox title and message, the idea read, a review flaw tag). Nothing
is suppressed: changes to alert rules are approve-first.
Each test fails on the code before the change."""
from __future__ import annotations

import pytest

from orchestrator import aiad_validation, alert_review
from orchestrator.ideas.policy import silence_duplicate_options
from orchestrator.ideas.store import ATTACHED_REASON, REENTRY_KEY, IdeaStore
from orchestrator.tests.test_monitor_links import at, make_idea
from orchestrator.tests.test_t1315_contract_owner import _eligible, _inbox_types, _pass, _staged_and_intraday


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


def _stored_ids(store) -> set[str]:
    with store.connect() as conn:
        return {r["idea_id"] for r in conn.execute("SELECT idea_id FROM ideas")}


def _pe(idea, strike: str = "210"):
    idea.contract = {**idea.contract, "option_type": "PE", "tradingsymbol": f"SWIGGYSIM26NOV{strike}PE",
                     "label": f"SWIGGYSIM {strike} PE"}
    return idea


# ── T-1352: one live idea per contract ──────────────────────────────────────────────────────────────────────────────

def test_one_idea_per_contract_a_second_lane_is_attached_not_created(store):
    staged, intraday = _staged_and_intraday(9600)
    _pass(store, staged)
    _pass(store, intraday, staged)
    assert _stored_ids(store) == {"s-bharti"}                       # old: i-bharti stored, tracked and listed
    assert _inbox_types(store, "i-bharti") == []
    listed = store.ideas(session=staged.opened_session.isoformat())
    assert [i["idea_id"] for i in listed] == ["s-bharti"]
    attached = listed[0]["attached"]
    assert [(a["idea_id"], a["family"], a["first_type"]) for a in attached] == [("i-bharti", "INTRADAY_BREAKOUT",
                                                                                  "NEW_IDEA")]
    assert "not a separate idea" in attached[0]["note"]
    with store.connect() as conn:                                   # the lane still shows it fired (GET /monitor)
        row = conn.execute("SELECT shown, reason FROM idea_notify_log WHERE idea_id='i-bharti'").fetchone()
    assert (row["shown"], row["reason"]) == (0, ATTACHED_REASON)
    item = next(i for i in store.notify_summary(staged.opened_session)["items"] if i["idea_id"] == "i-bharti")
    assert item["owner"] == "s-bharti" and item["label"] == "BHARTISIM26NOV1920CE"


def test_one_idea_per_contract_a_same_lane_repost_is_attached(store):
    """RADICO 4200 PE x4: the staged lane posted the same contract under new ideas."""
    first = make_idea("r-1", "RADICOSIM26NOV4200CE", 9601, "13:30")
    reposts = [make_idea(f"r-{n}", "RADICOSIM26NOV4200CE", 9601, "13:30") for n in (2, 3, 4)]
    _pass(store, first)
    _pass(store, first, *reposts)
    assert _stored_ids(store) == {"r-1"}                            # old: r-2 / r-3 / r-4 created and alerted
    assert _inbox_types(store, "r-1") == ["IDEA"]
    assert all(_inbox_types(store, r.idea_id) == [] for r in reposts)


def test_one_idea_per_contract_stays_attached_after_the_holder_stops(store):
    staged, intraday = _staged_and_intraday(9602)
    _pass(store, staged)
    _pass(store, intraday, staged)
    staged.status = "CLOSED"
    staged.emit("STOP_HIT", at("11:46"), 8.0, return_pct=-20.0, targets_hit=0)
    _pass(store, intraday, staged)
    intraday.emit("TARGET_1_HIT", at("12:02"), 11.0, return_pct=10.0, new_stop=10.0, final=False)
    _pass(store, intraday)
    assert _stored_ids(store) == {"s-bharti"}                       # its 11:15 entry was during the holder's life
    assert _inbox_types(store, "s-bharti") == ["IDEA", "STOP_HIT"]
    assert store.attached_ids(staged.opened_session) == {"i-bharti"}
    attached = store.idea("s-bharti")["attached"][0]
    assert attached["last_type"] == "TARGET_1_HIT"                  # its later events are recorded on the holder


def test_one_idea_per_contract_the_other_option_type_is_its_own_contract(store):
    staged, intraday = _staged_and_intraday(9603)
    intraday.contract = {**intraday.contract, "option_type": "PE"}
    _pass(store, staged)
    _pass(store, intraday, staged)
    assert _stored_ids(store) == {"s-bharti", "i-bharti"}
    assert _inbox_types(store, "i-bharti") == ["NEW_IDEA"]


def test_one_idea_per_contract_a_new_idea_after_the_holder_ended_is_created(store):
    staged = make_idea("s-1", "XSIM26OCT100CE", 9604, "10:00")
    _pass(store, staged)
    staged.status = "CLOSED"
    staged.emit("STOP_HIT", at("10:37"), 8.0, return_pct=-20.0, targets_hit=0)
    _pass(store, staged)
    later = make_idea("s-2", "XSIM26OCT100CE", 9604, "12:53")
    _pass(store, later)
    assert "s-2" in _stored_ids(store) and _inbox_types(store, "s-2") == ["IDEA"]


def test_one_idea_per_contract_a_held_holder_never_blocks_an_eligible_idea(store):
    staged, intraday = _staged_and_intraday(9605)
    _pass(store, staged, held=("s-bharti",))
    _pass(store, intraday, staged, held=("s-bharti",))
    assert "i-bharti" in _stored_ids(store) and _inbox_types(store, "i-bharti") == ["NEW_IDEA"]


def test_one_idea_per_contract_replay_store_and_non_deduplicating_callers_are_unchanged(tmp_path, store):
    replay = IdeaStore(tmp_path / "r.sqlite3", "REPLAY")
    replay.initialize()
    for target in (replay, store):
        staged, intraday = _staged_and_intraday(9606)
        if target is replay:
            silence_duplicate_options([staged, intraday])
        target.save_ideas([staged], screen=_eligible(staged))
        target.save_ideas([intraday, staged], screen=_eligible(intraday, staged))
        assert "i-bharti" in _stored_ids(target)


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
    assert alert_review.tag_reentry(ev, None, {})["status"] == alert_review.TAGGED
    assert alert_review.tag_reentry({"reentry": {}}, None, {})["status"] == alert_review.CLEAR
    assert alert_review.tag_reentry({"reentry": None}, None, {})["status"] == alert_review.UNAVAILABLE
    assert "REENTRY_AFTER_STOP" in alert_review.TAG_ORDER and alert_review.TAG_DEFINITIONS == "flaw_tags/2"
