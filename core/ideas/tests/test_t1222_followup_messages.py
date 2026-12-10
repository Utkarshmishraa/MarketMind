"""T-1222 (Liquide follow-up study 22 Oct): standard follow-up lines after an idea alert. SIMULATED ideas only.

* Target hit: the stop the ENGINE moved (lifecycle.step_option) is stated as a fact; no line suggests partial booking
  (not modelled, research-only T-1224).
* Stop moved: only the engine's own STOP_TRAILED, never "trail your stop".
* Every close: gross result, targets reached and the net R after costs (option_charges, the one formula) or
  "not computed" with its reason.
* Entry not triggered / no trade yet.
* Each follow-up is stored once per event and reaches the one alert service once (in-app only).
"""
from __future__ import annotations

from datetime import timedelta

import option_charges
from ideas import risk_budget
from ideas.ideas import lifecycle
from ideas.ideas.messages import NO_TRADE_YET, WHOLE_PLAN, net_result, render
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import at, make_idea
from ideas.tests.test_t363_message_wording import FORBIDDEN, texts

PARAMS = {"exits": {}}
COSTS = risk_budget.load_costs()


def bar(hm: str, o: float, h: float, low: float, c: float) -> Bar:
    return Bar(at(hm) - timedelta(minutes=1), o, h, low, c, 1000)


def active_idea():
    idea = make_idea("t1222", "X26OCT100CE", 7001, when="10:00")   # entry 10, stop 8, targets 11 / 12 / 13, lot 100
    idea.emit("ACTIVATED", at("10:01"), 10.0, stop=8.0, targets=[11.0, 12.0, 13.0])
    return idea


def step(idea, hm, o, h, low, c):
    return lifecycle.step_option(idea, bar(hm, o, h, low, c), 1, PARAMS)


def test_target_1_states_the_engine_moved_stop_and_never_suggests_partial_booking():
    idea = active_idea()
    [t1] = step(idea, "10:10", 10.2, 11.1, 10.1, 11.0)
    assert t1.type == "TARGET_1_HIT" and idea.stop == 10.0           # the engine moved its stop to cost
    text = render(idea, t1, costs=COSTS)
    assert "🎯 Target 1 hit" in text
    assert "Stop moved by the engine to ₹10 (cost)" in text and "Next: Target 2 ₹12" in text and WHOLE_PLAN in text
    assert "book" not in text.lower() and "partial" not in text.lower()   # old text: "with more lots you may book part"
    assert "Result:" not in text                                         # the idea is still open


def test_stop_moved_is_a_fact_of_the_engine_not_an_instruction():
    idea = active_idea()
    event = idea.emit("STOP_TRAILED", at("10:20"), 11.8, new_stop=10.5, previous_stop=10.0, reason="TRAILING", peak=11.9,
                      return_pct=18.0, next_target_number=2, next_target=12.0, final_target=13.0, locked_pct=5.0)
    text = render(idea, event)
    assert text.startswith("🔒 Stop moved — X26OCT100CE")
    assert "The engine's stop is now ₹10.50 (was ₹10" in text and "Trail your stop" not in text and "Plan rule: move" not in text


def test_final_target_closes_with_net_r_after_costs():
    idea = active_idea()
    events = step(idea, "10:10", 10.2, 13.2, 10.1, 13.0)
    final = events[-1]
    assert final.type == "TARGET_3_HIT" and final.detail["final"] and idea.status == "CLOSED"
    text = render(idea, final, costs=COSTS)
    money = option_charges.trade_net(10.0, 13.0, 100, COSTS, risk=2.0, symbol="X26OCT100CE", at_entry=idea.entry_at, at_exit=final.at)
    expected = money["net_r"]
    assert money["slippage"] > 0 and expected < ((13.0 - 10.0) * 100 - money["charges"]) / ((10.0 - 8.0) * 100)
    assert net_result(idea, final, COSTS)["net_r"] == round(expected, 2)
    assert "🏁 Final target 3 hit" in text and "Book full profit" not in text
    assert f"📊 Result: +30.00% gross · targets reached 3 of 3 · net {expected:+.2f} R after charges and estimated spread, at card prices (1 lot of 100" in text


def test_stop_after_target_1_reports_targets_reached_and_net_r():
    idea = active_idea()
    step(idea, "10:10", 10.2, 11.1, 10.1, 11.0)
    [stop] = step(idea, "10:20", 10.4, 10.5, 9.9, 10.0)
    assert stop.type == "TRAILING_STOP_HIT" and stop.price == 10.0
    text = render(idea, stop, costs=COSTS)
    assert "targets reached 1 of 3" in text and " R after charges and estimated spread, at card prices (1 lot of 100" in text
    assert net_result(idea, stop, COSTS)["net_r"] < 0                     # flat premium: the charges make it a small loss


def test_net_r_not_computed_without_costs_or_for_equity():
    idea = active_idea()
    [stop] = step(idea, "10:10", 9.0, 9.1, 7.5, 7.8)
    assert stop.type == "STOP_HIT"
    assert "net R after costs: not computed (charges config unavailable)" in render(idea, stop)
    eq = lifecycle.Idea(idea_id="eq", kind="EQUITY", symbol="SIMSTOCK", side="BUY", family="BREAKOUT", horizon="FLASH",
                        entry=100.0, entry_at=at("10:00"), stop=95.0, targets=[110.0], reasons=["SIMULATED"],
                        opened_session=at("10:00").date())
    hit = eq.emit("TARGET_HIT", at("11:00"), 110.0, return_pct=10.0, horizon="FLASH")
    assert "net R after costs: not computed (charges are modelled for options only)" in render(eq, hit)


def test_entry_not_triggered_and_no_trade_yet_lines():
    by_type, _ = texts()
    assert NO_TRADE_YET in by_type["WATCHLIST"]
    _, idea = texts()                          # a SIMULATED idea posted at 10:06 ("above 5.10")
    idea.events = [e for e in idea.events if e.type != "ACTIVATED"]   # the entry never traded
    idea.status = "EXPIRED"
    expired = idea.emit("IDEA_EXPIRED", at("15:00"), 5.1)
    text = render(idea, expired)
    assert expired.type == "IDEA_EXPIRED" and "⌛ Entry not triggered" in text and "No trade was opened by this plan" in text
    assert "Result:" not in text
    for word in FORBIDDEN:
        assert word.lower() not in text.lower()


def test_follow_ups_are_stored_once_and_reach_the_alert_service_once(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    idea = active_idea()
    store.save_ideas([idea])
    step(idea, "10:10", 10.2, 11.1, 10.1, 11.0)
    step(idea, "10:20", 10.4, 10.5, 9.9, 10.0)
    first = store.save_ideas([idea])
    again = store.save_ideas([idea])                                      # the next pass sees the same events
    assert [i["payload"]["event_type"] for i in first] == ["TARGET_1_HIT", "TRAILING_STOP_HIT"] and again == []
    # T-3972: each title leads with what to do, from the engine's own move
    assert "Stop now at cost: TARGET 1 HIT" in first[0]["title"] and "Exit: TRAILING STOP HIT" in first[1]["title"]
    closed = next(i for i in first if i["payload"]["event_type"] == "TRAILING_STOP_HIT")
    assert "📊 Result:" in closed["message"] and " R after charges and estimated spread" in closed["message"]   # the store passes costs.yaml
    with store.connect() as conn:
        refs = conn.execute("SELECT producer_ref, COUNT(*) FROM alert_refs WHERE producer_ref IN (?, ?) GROUP BY producer_ref",
                            [i["event_id"] for i in first]).fetchall()
    assert sorted(n for _, n in refs) == [1, 1]
