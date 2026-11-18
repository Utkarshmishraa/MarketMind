"""T-3358 (board review 12 Nov 2026, options trader: 94 of 116 lane alerts were My strategy rows, most graded NO EDGE in
their own config, and the alert said nothing of it). Owner rule (6-7 Nov 2026): My strategies publish live alerts with
their labels; they are never switched off and a sent alert is never hidden or retracted. So the evidence grade is named
on every My strategy alert (its title and its Desk chip) and the Desk ranks a No edge row below the Proven / Small edge
rows of its band and group, keeping every row. Fixed instants, SIMULATED contracts and quotes, a real ideas store.
Fails on the old code: the title had no grade, the chip said only "My strategy" and the order was newest first."""
from __future__ import annotations

import pytest

from ideas import desk_view
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import fire, record
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t3266_desk_view import idea, monitor_result
from ideas.tests.test_t3286_lane_alert_noise import CLOSE, TATA, _alerted


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _mine(grade: str, family: str = "MY_EMA_9_20_30_BREAKOUT") -> fire.Trigger:
    return fire.Trigger(f"t-{family}", "TATAPOWER", "CE", family, fire.MY_STRATEGY, None, CLOSE, 365.0, 325.0, grade)


def test_a_my_strategy_alert_names_its_grade_in_its_title(store):
    out = record.record(store, _alerted(_mine(my_strategies.NO_EDGE_WORD)))
    assert out["state"] == record.ALERTED                                   # still alerted: never switched off
    assert out["inbox"]["title"].startswith("My strategy · No edge yet · TATAPOWER 360 CE · entry 9.6")
    assert out["inbox"]["payload"]["option_lane"]["grade"] == "No edge yet"


def test_a_watch_list_alert_title_is_unchanged(store):
    trigger = fire.Trigger("t-w", "TATAPOWER", "CE", "WATCH", "watchlist", None, CLOSE, 365.0, 325.0, "Not graded")
    assert record.record(store, _alerted(trigger, contract=TATA))["inbox"]["title"].startswith("TATAPOWER 360 CE")


def test_edge_rank_orders_the_grade_words():
    words = [my_strategies.NO_EDGE_WORD, "Not graded", "Small edge", "Proven", None, "something else"]
    assert [my_strategies.edge_rank(w) for w in words] == [3, 2, 1, 0, 2, 2]


def _graded(eid: str, hm: str, grade: str | None) -> dict:
    row = idea(eid, "TATAMOTORS", hm)
    row["payload"]["detail"]["my_strategy"] = True
    row["payload"]["contract"]["tradingsymbol"] += eid   # T-4054: one card per contract, so each row is its own contract
    if grade is not None:
        row["payload"]["option_lane"] = {"grade": grade}
    return row


def test_the_desk_ranks_no_edge_rows_below_proven_and_small_edge_and_keeps_every_row():
    rows = [_graded("N1", "10:05", my_strategies.NO_EDGE_WORD), _graded("S1", "10:05", "Small edge"),
            _graded("P1", "10:05", "Proven"), _graded("U1", "10:05", None)]   # T-3825: same change time, so the rank below breaks the tie (newest change is first otherwise)
    body = desk_view.build(monitor_result(queue={"items": rows, "blocked": [], "hard_to_exit": [], "held": [],
                                                "notices": [], "watch": []}), {"version": "m"})
    mine = [r for r in body["rows"] if r["key"] in {"idea:N1", "idea:S1", "idea:P1", "idea:U1"}]
    assert [r["key"] for r in mine] == ["idea:P1", "idea:S1", "idea:U1", "idea:N1"]   # old: newest first, N1 on top
    chips = {r["key"]: [c for c in r["chips"] if c["text"].startswith("My strategy")][0] for r in mine}
    assert chips["idea:N1"] == {"text": "My strategy · No edge yet", "tone": "act"}
    assert chips["idea:P1"]["text"] == "My strategy · Proven" and chips["idea:U1"]["text"] == "My strategy"
    assert {r["status"] for r in mine} == {"Ready"}                                   # the grade never changes a status
