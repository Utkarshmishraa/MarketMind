"""T-1356: the /monitor queue lanes give ONE card per idea, on its latest stage, and APPROACHING notices are listed under
"Waiting for entry" (queue.notices), never in "To decide" (queue.items) or its counts.

Live 22 Oct 14:55 (read-only engine review): 11 ideas were listed in both watch (their WATCHLIST event) and blocked (their
IDEA event); 19 of the 24 "To decide" items were APPROACHING notices, every one REFUSED as "a notice, not an entry".
Root cause: _monitor_finish split the pending inbox EVENTS into lanes, one card per event, and APPROACHING is an entry
event (lapse rules), so it landed in items. Every row here is SIMULATED; no Kite, no orders."""
from __future__ import annotations

import asyncio

from ideas.ideas import monitor, monitor_build, monitor_cards
from ideas.tests.test_monitor_links import at, contract, env  # noqa: F401 - env is a fixture

LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")


def _row(store, event_id: str, idea_id: str, event_type: str, when: str, symbol: str = "X26OCT100CE") -> None:
    store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"{event_type} {idea_id} (SIMULATED)",
                       message=f"SIMULATED {event_type}", symbol="X", event_at=at(when).isoformat(),
                       payload={"idea_id": idea_id, "event_type": event_type, "symbol": "X", "kind": "OPTION",
                                "contract": contract(symbol, 1)})


def _build(store, blocked: set[str]):
    async def gate(items):   # the risk gate's verdict on each entry card (BLOCK for the named events)
        for item in items:
            item["risk_gate"] = {"verdict": "BLOCK" if item["event_id"] in blocked else "PASS", "checks": []}
    return asyncio.run(monitor_build.build_monitor(store, "http://tracker.test", (None, None), gate, now=at("10:05")))


def _cards(body) -> dict[str, list[tuple[str, dict]]]:
    out: dict[str, list] = {}
    for lane in LANES:
        for item in body["queue"].get(lane) or []:
            out.setdefault(item["payload"]["idea_id"], []).append((lane, item))
    return out


def test_one_card_per_idea_on_its_latest_stage_with_earlier_events(env):  # noqa: F811
    store, _ = env
    _row(store, "a-watch", "A", "WATCHLIST", "09:30")        # A: watched, then its entry, blocked by the gate
    _row(store, "a-idea", "A", "IDEA", "10:00")
    _row(store, "c-idea", "C", "IDEA", "09:40", "X26OCT110CE")   # C: entry, then activated
    _row(store, "c-act", "C", "ACTIVATED", "09:55", "X26OCT110CE")
    _row(store, "d-appr", "D", "APPROACHING", "09:58", "X26OCT120CE")   # D: notice, then its entry
    _row(store, "d-idea", "D", "IDEA", "10:01", "X26OCT120CE")
    body = _build(store, blocked={"a-idea"})
    cards = _cards(body)
    assert {k: len(v) for k, v in cards.items()} == {"A": 1, "C": 1, "D": 1}   # old: A twice (watch + blocked), C, D twice
    lane, a = cards["A"][0]
    assert lane == "blocked" and a["event_id"] == "a-idea"
    assert [(e["event_id"], e["event_type"], e["lane"]) for e in a["earlier_events"]] == [("a-watch", "WATCHLIST", "watch")]
    lane, c = cards["C"][0]
    assert lane == "items" and c["event_id"] == "c-act"
    assert [e["event_id"] for e in c["earlier_events"]] == ["c-idea"]
    lane, d = cards["D"][0]
    assert lane == "items" and d["event_id"] == "d-idea" and d["earlier_events"][0]["event_type"] == "APPROACHING"
    assert body["queue"]["watch"] == [] and body["queue"]["notices"] == []
    assert body["counts"]["queue"] == 2 and body["counts"]["blocked"] == 1   # C and D to decide; A blocked


def test_one_card_per_idea_approaching_notice_waits_for_entry_not_to_decide(env):  # noqa: F811
    store, _ = env
    _row(store, "b-appr", "B", "APPROACHING", "09:50")
    _row(store, "e-idea", "E", "IDEA", "10:00", "X26OCT130CE")
    body = _build(store, blocked=set())
    queue = body["queue"]
    assert [i["event_id"] for i in queue["notices"]] == ["b-appr"]
    assert [i["event_id"] for i in queue["items"]] == ["e-idea"]           # old: b-appr was a "To decide" card too
    assert body["counts"]["queue"] == 1 and queue["counts"]["pending_by_segment"]["FNO"] == 1
    assert queue["counts"]["notices"] == 1 and "earlier_events" not in queue["notices"][0]


def test_one_card_per_idea_rows_without_an_idea_are_kept():
    plan = {"event_id": "plan", "category": "INDEX_PLAN", "payload": {}, "event_at": at("09:20").isoformat()}
    other = {"event_id": "plan2", "category": "INDEX_PLAN", "payload": {}, "event_at": at("09:21").isoformat()}
    out = monitor_cards.one_card_per_idea({"watch": [plan, other]})
    assert [i["event_id"] for i in out["watch"]] == ["plan", "plan2"] and "earlier_events" not in plan


def test_one_card_per_idea_desk_view_trims_the_notices_lane():
    from ideas.ideas import read_views
    notice = {"event_id": "n", "payload": {"idea_id": "N", "event_type": "APPROACHING"}, "history": [{"to": "x"}],
              "message": "SIMULATED"}
    view = read_views.desk_view({"queue": {"notices": [notice]}})
    assert "message" not in view["queue"]["notices"][0] and "queue.notices" in view["detail"]["lanes"]
