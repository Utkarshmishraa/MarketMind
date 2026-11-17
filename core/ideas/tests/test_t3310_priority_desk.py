"""T-3310 (owner 12 Nov 2026: "make sure their alerts reach the Desk on priority and with alerts"): the ideas service reads
the night's paper priority list (ideas/ideas/priority_list.py, written by backtest.research.priority) and

* ranks a listed setup's idea first inside its band in Ideas, with a "Priority: ... on paper" chip whose title and first
  line are the evidence; its band and status are unchanged (priority never makes an idea Ready);
* stamps the setup's idea alerts with ``priority`` {label, evidence} and the list's rank weight, and the feed keeps it;
* lists nothing from a missing, foreign or expired list.

Old behaviour: no list was read; Desk rows ranked by band and group only, alerts carried no priority. SIMULATED rows, fixed
dates, no Kite, no orders."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ideas import alert_budget, desk_view
from ideas.alerts import feed
from ideas.ideas import desk_action, idea_rank, priority_list
from ideas.tests.test_t3266_desk_view import idea, monitor_result

ENTRY = {"family": "MY_GOOD", "grade": "SMALL EDGE", "label": "Priority: small edge on paper",
         "evidence": "40 paper trades over 8 sessions, wins 55%, under stress Rs +12,000 after costs"}
BODY = {"schema": priority_list.SCHEMA, "session": "2026-11-11", "valid_until": "2026-11-13", "listed": [ENTRY]}
LISTED = {"MY_GOOD": {"label": ENTRY["label"], "grade": ENTRY["grade"], "evidence": ENTRY["evidence"]}}
NOW = datetime(2026, 11, 12, 5, 0, tzinfo=timezone.utc)


def test_the_list_counts_only_while_valid_and_only_in_its_own_schema(tmp_path):
    assert priority_list.listed(BODY, "2026-11-12") == LISTED
    assert priority_list.listed(BODY, "2026-11-13") == LISTED
    assert priority_list.listed(BODY, "2026-11-16") == {}            # the night did not rebuild it: it stops promoting
    assert priority_list.listed({**BODY, "schema": "other/1"}, "2026-11-12") == {}
    assert priority_list.current("2026-11-12", tmp_path, backtest={}) == {}        # no file: nothing listed
    (tmp_path / priority_list.FILE_NAME).write_text(json.dumps(BODY), encoding="utf-8")
    assert priority_list.current("2026-11-12", tmp_path, backtest={}) == LISTED
    (tmp_path / priority_list.FILE_NAME).write_text("{not json", encoding="utf-8")
    assert priority_list.current("2026-11-12", tmp_path, backtest={}) == {}


def _with_family(item: dict, family: str) -> dict:
    item["payload"]["family"] = family
    return item


def test_a_listed_setup_ranks_first_in_its_band_with_its_label_and_evidence():
    queue = {"items": [_with_family(idea("O1", "NIFTY", "10:05"), "STAGED_BREAKOUT"),
                       _with_family(idea("S1", "RELIANCE", "10:05", kind="EQUITY"), "MY_GOOD"),   # T-3825: same change time, so the rank below breaks the tie (newest change is first otherwise)
                       _with_family(idea("W1", "INFY", "10:30", action="WATCH"), "MY_GOOD")],
             "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [], "why_none": {"text": ""}}
    before = desk_view.build(monitor_result(queue=queue), {"version": "m1"})
    after = desk_view.build(monitor_result(queue=queue), {"version": "m1"}, priority=LISTED)
    act = lambda body: [r["key"] for r in body["rows"] if r["band"] == "act" and r["kind"] == "idea"]  # noqa: E731
    assert act(before) == ["idea:O1", "idea:S1"]
    assert act(after) == ["idea:S1", "idea:O1"]
    s1 = next(r for r in after["rows"] if r["key"] == "idea:S1")
    assert s1["priority"] == {"label": ENTRY["label"], "evidence": ENTRY["evidence"]}
    assert s1["chips"][0] == {"text": ENTRY["label"], "tone": "ok", "title": ENTRY["evidence"]}
    assert s1["lines"][0].startswith("40 paper trades over 8 sessions")
    # a listed idea that is not Ready stays on Watch with its own status: priority never makes it takeable
    w1 = next(r for r in after["rows"] if r["key"] == "idea:W1")
    assert (w1["band"], w1["status"]) == ("watch", "Watch") and "priority" in w1
    o1 = next(r for r in after["rows"] if r["key"] == "idea:O1")
    assert "priority" not in o1 and all(c["text"] != ENTRY["label"] for c in o1["chips"])


def test_a_listed_setups_alert_carries_priority_and_ranks_above_verified():
    flow = alert_budget.load_config()["idea_flow"]
    assert flow["rank_weights"]["priority"] > flow["rank_weights"]["verified"]
    mine, other = _with_family(idea("S1", "RELIANCE", "10:20"), "MY_GOOD"), _with_family(idea("O1", "NIFTY", "10:05"), "STAGED_BREAKOUT")
    alerts = [{"event_type": "IDEA", "idea_id": "I-S1", "tradingsymbol": "RELIANCE26N1025300CE"},
              {"event_type": "READY_TO_TAKE", "idea_id": "I-O1", "tradingsymbol": "NIFTY26N1025300CE"}]
    desk_action.stamp_idea_flow(alerts, {"items": [mine, other]}, {}, flow, LISTED)
    assert alerts[0]["priority"] == {"label": ENTRY["label"], "evidence": ENTRY["evidence"]}
    assert "priority" not in alerts[1]
    assert alerts[0]["rank"] > alerts[1]["rank"]
    assert "priority" in feed.IDEA_ROW_KEYS
    assert feed._idea_row({**alerts[0], "event_id": "e1"})["priority"] == alerts[0]["priority"]
    # without the list nothing changes
    plain = [{"event_type": "IDEA", "idea_id": "I-S1"}]
    desk_action.stamp_idea_flow(plain, {"items": [mine]}, {}, flow)
    assert "priority" not in plain[0]
    assert idea_rank.fired_stamp(mine, NOW, "action", flow, priority=True)["inputs"]["priority"] is True
