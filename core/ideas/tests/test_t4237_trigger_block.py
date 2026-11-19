"""T-4237 (owner 19 Nov 2026: the idea shows almost every detail but not the chart snippet telling where and when the
breakout happened; he enters without checking the chart and feels the alert came too late): every entry idea's case carries
a ``trigger`` block (ideas/desk_view_trigger.py): the rule in words, the signal candle (IST time, candle length, the level it
broke), the alert time and the lag, the move since the signal (underlying and contract), the idea's OWN late word and the
levels the snippet draws in their panes.

Fails on the old code: the case carried no trigger, so neither the page nor the rail could say which candle fired the idea,
how long after it the alert came, or how far the price had run. Mocked items with a fixed IST day; no Kite, no network."""
from __future__ import annotations

import copy
from datetime import date

from ideas import desk_view_trigger, idea_detail
from ideas.tests.test_t3266_desk_view import idea

TODAY = date(2026, 11, 9)
PARAMS = {"option_lane": {"pick_candle_minutes": 5, "shock": {"candle_minutes": 5}}}
LANE = {"source": "index", "source_words": "Index", "level": 25300.0, "spot": 25312.0,
        "bar_close_at": "2026-11-09T10:15:00+05:30", "fired_at": "2026-11-09T10:15:07+05:30", "state": "ALERTED",
        "audit": {"scenario": {"name": "Strong running trend"}}}


def lane_idea(**over):
    item = idea("L1", "NIFTY", "10:15")
    item["received_at"] = "2026-11-09T04:47:00+00:00"   # 10:17 IST
    item["payload"].update({"event_type": "NEW_IDEA", "price": 120.5, "exchange": "NFO"})
    item["payload"]["contract"].update({"option_type": "CE", "exchange": "NFO", "strike": 25300.0})
    item["payload"]["detail"].update({"stop": 101.25, "targets": [140.0, 160.0], "underlying_invalidation": 25210.0})
    item["payload"]["option_lane"] = copy.deepcopy(LANE)
    item["stop_pair"] = {"stop_now": 110.0, "stop_initial": 101.25}
    item.update(over)
    return item


def block(item, **kw):
    kw.setdefault("index_now", {"NIFTY": 25413.0})
    return desk_view_trigger.trigger_of(item, today=TODAY, params=PARAMS, names={}, **kw)


def test_the_two_lines_say_rule_candle_level_lag_and_the_move_since():
    t = block(lane_idea())
    assert t["lines"]["rule"] == "Rule: Index · Strong running trend"
    # 25,413 against 25,312 at the signal: +0.4 %; the premium 121.0 (the ask) against the entry 120.5: +0.4 %
    assert t["lines"]["signal"] == ("Signal 10:15 (5-minute close above 25,300) · alert 10:17, 2 min later · "
                                    "NIFTY 50 +0.4 %, option +0.4 % since the signal")
    assert t["signal"]["candle_minutes"] == 5 and t["signal"]["level"] == 25300.0 and t["signal"]["direction"] == "up"
    assert t["alert"]["lag_s"] == 120.0
    assert t["chart"] == {"symbol": "NIFTY", "contract": "NIFTY26N1025300CE", "exchange": "NFO", "kind": "OPTION",
                          "strike": 25300.0, "option_type": "CE", "timeframe": "5minute"}


def test_the_levels_are_the_ones_the_snippet_draws_in_their_panes():
    item = lane_idea()
    item["risk_gate"] = {"checks": [{"name": "premium_chase", "status": "PASS", "value": 0.4, "limit": 5.0}]}
    lv = block(item)["levels"]
    assert lv["broke"] == 25300.0 and lv["invalidation"] == 25210.0                  # on the underlying
    assert lv["entry"] == 120.5 and lv["zone_high"] == 126.53                        # the entry plus the gate's own 5 % chase limit
    assert lv["stop_now"] == 110.0 and lv["stop_initial"] == 101.25 and lv["targets"] == [140.0, 160.0]


def test_late_follows_the_ideas_own_chase_check_and_names_why():
    item = lane_idea()
    item["risk_gate"] = {"checks": [{"name": "premium_chase", "status": "FAIL", "value": 6.2, "limit": 5.0}]}
    late = block(item)["late"]
    assert late == {"word": "Late", "why": "the price ran +6.2 % past the entry; chase limit 5 %"}


def test_late_follows_the_stored_late_detection_and_a_lane_decision_made_too_late():
    item = lane_idea()
    item["payload"]["detail"]["late_detection"] = {"reason": "seen 99 s after its bar closed (target 90 s)", "seconds": 99.2}
    assert block(item)["late"]["why"] == "seen 99 s after its bar closed (target 90 s)"
    missed = lane_idea()
    missed["payload"]["option_lane"]["state"] = "MISSED"
    missed["payload"]["option_lane"]["words"] = "decided 9 min after its candle"
    assert block(missed)["late"] == {"word": "Late", "why": "decided 9 min after its candle"}


def test_with_no_stored_rule_the_block_says_the_lag_and_never_a_late_word():
    t = block(lane_idea())
    assert t["late"] is None and t["alert"]["lag_text"] == "2 min later"


def test_an_alert_sent_later_than_it_was_written_is_measured_to_the_send():
    item = lane_idea(lifecycle={"state": "READY", "sent_at": "2026-11-09T04:51:30+00:00"})   # 10:21:30 IST
    t = block(item)
    assert t["alert"]["at_text"] == "10:21" and t["alert"]["lag_text"] == "6 min later" and t["alert"]["lag_s"] == 390.0


def test_a_signal_of_another_day_says_its_date():
    t = desk_view_trigger.trigger_of(lane_idea(), today=date(2026, 11, 10), params=PARAMS, names={})
    assert t["signal"]["at_text"] == "9 Nov 10:15" and t["lines"]["signal"].startswith("Signal 9 Nov 10:15 (")


def test_a_stock_setup_uses_its_family_name_its_15_minute_candle_and_its_own_trigger_words():
    item = idea("S1", "SBIN", "13:00", kind="EQUITY")
    item["payload"].update({"event_type": "IDEA", "family": "STOCK_BREAKOUT", "price": 1081.1})
    item["payload"]["detail"].update({"stop": 1047.25, "targets": [1108.15], "trigger_level": 1079.03})
    item["received_at"] = "2026-11-09T07:31:00+00:00"   # 13:01 IST
    item["equity_quote"] = {"ltp": 1090.0}
    t = desk_view_trigger.trigger_of(item, today=TODAY, params=PARAMS, names={"STOCK_BREAKOUT": "Stock breakout (cash)"})
    assert t["lines"]["rule"] == "Rule: Stock breakout (cash)"
    assert t["signal"]["candle_minutes"] == 15 and t["chart"]["timeframe"] == "15minute" and t["chart"]["contract"] is None
    assert t["lines"]["signal"] == "Signal 13:00 (15-minute close above 1,079.03) · alert 13:01, 60 s later · SBIN +0.8 % since the signal"


def test_an_update_or_exit_row_has_no_trigger():
    item = idea("X1", "SBIN", "13:00", kind="EQUITY")
    item["payload"]["event_type"] = "STOP_TRAILED"
    assert desk_view_trigger.trigger_of(item, today=TODAY, params=PARAMS, names={}) is None


def test_the_signal_time_missing_is_said_and_never_guessed():
    item = lane_idea()
    item["payload"]["option_lane"].pop("bar_close_at")
    item.pop("event_at")
    t = block(item)
    assert t["lines"]["signal"].startswith("Signal time not stored") and t["alert"]["lag_s"] is None


def test_the_served_case_carries_the_trigger_in_plain_words_without_codes():
    case = idea_detail.build(lane_idea(), "take", index_now={"NIFTY": 25413.0})
    t = case["idea"]["trigger"]
    assert t["lines"]["rule"].startswith("Rule: ") and "_" not in t["lines"]["rule"]
    assert t["chart"]["contract"] == "NIFTY26N1025300CE"


def test_the_lane_stores_the_underlying_price_of_its_trigger_candle():
    from datetime import datetime, timedelta, timezone
    from ideas.ideas.option_lane import record
    from ideas.ideas.option_lane.fire import Trigger
    ist = timezone(timedelta(hours=5, minutes=30))
    close = datetime(2026, 11, 9, 10, 15, tzinfo=ist)
    trigger = Trigger("t1", "NIFTY", "CE", "FAM", "index", 25300.0, close, 25312.0, 25210.0, "Not graded")
    facts = record._lane_facts(record.Decision(trigger, record.ALERTED, "ok", close + timedelta(seconds=7), 0.1), "NIFTY CE")
    assert facts["spot"] == 25312.0 and facts["level"] == 25300.0


def test_a_staged_index_family_is_judged_on_1_minute_candles():
    from ideas.ideas.lifecycle import STAGED_FAMILIES
    item = idea("X2", "NIFTY", "10:15")
    item["payload"].update({"event_type": "IDEA", "family": sorted(STAGED_FAMILIES)[0]})
    t = desk_view_trigger.trigger_of(item, today=TODAY, params=PARAMS, names={})
    assert t["signal"]["candle_minutes"] == 1 and t["chart"]["timeframe"] == "minute"
