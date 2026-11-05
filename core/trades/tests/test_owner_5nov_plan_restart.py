"""Owner decision 5 Nov 2026 13:45 ("Restart the plan"): NIFTY NOV 23450 CE's trailing stop 594.30 was hit Wed 4 Nov
10:17 and the leg was still held at ~1,129 a day later; its card said "Exit — the trailing stop 594.30 was hit" with T3
681.15 as its last target, and nothing (targets, trail, alerts) ran for it any more. Now a leg still open after its rule
stop was recorded hit restarts the rule plan once per hit (trades.plan_restart): targets, the +1 R extension and the
ladder run again from the price, one PLAN_RESTARTED event, the verdict says "Held past the rule stop (restarted HH:MM)",
and a later stop hit ends it again. Mocked server and ideas service, fixed clock, SIMULATED prices; no Kite, no orders.
Each tracker test fails on the old code (no restart: the stop hit stays the end of the plan)."""
from __future__ import annotations

from datetime import datetime, timedelta

from trades import plan_restart
from trades.tests.test_owner_5nov_targets_extend import at_price, env, of, opened  # noqa: F401  (LadderUp fixture)
from trades.tests.test_t400_alerts import IST, NOW

CFG = {"after_minutes": 15.0}


def stopped(tracker, up):
    """Entry 120, stop 96 (R 24), targets 150 / 170 / 190: T1 at 151 (the ladder moves the stop to the entry 120), then
    the trailed stop 120 hit at 119 at 10:02. The leg stays held."""
    opened(up)
    at_price(tracker, up, 0, 121.5)
    at_price(tracker, up, 1, 151.0)
    view = at_price(tracker, up, 2, 119.0)
    assert [e["type"] for e in view["events"]].count("TRAILING_STOP_HIT") == 1
    return view


def test_a_leg_held_past_its_rule_stop_restarts_the_plan_once(env):
    tracker, up = env
    stopped(tracker, up)
    view = at_price(tracker, up, 7, 200.0)                       # 5 minutes after the hit: the alert's time
    assert not of(view, plan_restart.PLAN_RESTARTED) and view["verdict"]["reason"] == "STOP_HIT_RECORDED"
    view = at_price(tracker, up, 20, 200.0)                      # still held 18 minutes after the hit
    [event] = of(view, plan_restart.PLAN_RESTARTED)              # old: none, the plan ended at the stop for good
    assert event["summary"] == ("Plan restarted 10:20 · held past the rule stop hit Thu 10:02 · new stop 170.00 · "
                                "next target T4 214.00")
    assert view["levels"]["current_stop"] == 170.0               # the ladder after T3 (T2), above the old stop 120
    assert view["levels"]["targets"][3:] == [214.0, 238.0, 262.0]  # extended from the first entry's R 24
    assert view["level_hits"]["targets_hit"] == 3 and view["level_hits"]["stop"] is None
    assert view["verdict"]["headline"].startswith("Held past the rule stop (restarted 10:20) · ")
    assert view["verdict"]["action"] != "EXIT"
    view = at_price(tracker, up, 21, 205.0)
    assert len(of(view, plan_restart.PLAN_RESTARTED)) == 1        # once per hit


def test_a_later_stop_hit_ends_the_restarted_plan_again(env):
    tracker, up = env
    stopped(tracker, up)
    at_price(tracker, up, 20, 200.0)
    view = at_price(tracker, up, 21, 169.0)                       # through the restarted plan's stop 170
    hits = [e for e in view["events"] if e["type"] == "TRAILING_STOP_HIT"]
    assert len(hits) == 2 and hits[-1]["level"] == 170.0          # old: the second hit was the first one's event id
    assert view["verdict"]["action"] == "EXIT" and not view["verdict"]["headline"].startswith("Held past")
    view = at_price(tracker, up, 25, 200.0)                       # back above: the second hit now ends the plan
    assert view["verdict"]["reason"] == "STOP_HIT_RECORDED"
    view = at_price(tracker, up, 30, 200.0)                     # 9 minutes later: not yet
    assert len(of(view, plan_restart.PLAN_RESTARTED)) == 1


def test_no_restart_while_the_price_is_through_the_stop_or_with_your_own_plan(env):
    tracker, up = env
    stopped(tracker, up)
    view = at_price(tracker, up, 20, 115.0)                       # still below the stop 120: restarting would hit it
    assert not of(view, plan_restart.PLAN_RESTARTED)


def test_due_rules():
    hit = {"type": "TRAILING_STOP_HIT", "at": "2026-11-04T04:47:27+00:00", "level": 594.3, "stop_source": "MIA_RULE"}
    pos = {"status": "OPEN", "side": "BUY", "ltp": 1128.7, "current_stop": 594.3, "levels": {"status": "AVAILABLE"}}
    next_day = datetime(2026, 11, 5, 9, 16, tzinfo=IST)
    assert plan_restart.due(pos, hit, next_day, CFG)               # an earlier session's hit: at the next read
    same_day = datetime(2026, 11, 4, 10, 20, tzinfo=IST)
    assert not plan_restart.due(pos, hit, same_day, CFG)           # 3 minutes old
    assert not plan_restart.due(pos, {**hit, "stop_source": "BROKER_GTT"}, next_day, CFG)   # your GTT stop: never
    assert not plan_restart.due({**pos, "plan_restarts": [{"after_hit_at": hit["at"]}]}, hit, next_day, CFG)
    assert not plan_restart.due({**pos, "status": "CLOSED"}, hit, next_day, CFG)
    assert not plan_restart.due(pos, hit, next_day, None)
    assert plan_restart.load_config() == {"after_minutes": 15.0}


def test_the_live_leg_restart_words():
    pos = {"tradingsymbol": "NIFTY26NOV23450CE", "ltp": 1128.7, "current_stop": 1015.15, "targets_hit": 8,
           "levels": {"targets": [576.65, 627.9, 681.15, 764.65, 848.15, 931.65, 1015.15, 1098.65, 1182.15, 1265.65,
                                  1349.15]}}
    hit = {"type": "TRAILING_STOP_HIT", "at": "2026-11-04T04:47:27+00:00", "level": 594.3}
    restart = plan_restart.record({**pos, "current_stop": 594.3}, hit, NOW)
    _text, summary, extra = plan_restart.event(pos, restart, datetime(2026, 11, 5, 13, 50, tzinfo=IST))
    assert summary == ("Plan restarted 13:50 · held past the rule stop hit Wed 10:17 · new stop 1,015.15 · "
                       "next target T9 1,182.15")
    assert extra["previous_stop"] == 594.3
