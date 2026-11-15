"""T-3286 (owner 9 Nov 2026: 974 alerts in one session, 258 NEW_IDEA + 234 READY_TO_TAKE, ~400 exits of ideas never taken).
Fixed instants, SIMULATED quotes and contracts, a real ideas store. Each test fails on the code before T-3286:

* (a) an options-lane idea was alerted twice: its NEW_IDEA (sent after the four checks) and a READY_TO_TAKE seconds later;
* (b) the lifecycle of an idea the owner does not hold is INFO (a Desk row, never a sound or a phone notice); pinned here;
* (c) "TATAPOWER 360 CE · entry 9.6 · stop 0.05 · T1 19.15": a 20 ATR backstop row's premium stop collapsed to one tick
  and its 1 R target to twice the entry;
* (d) My strategies fired up to 6 times a stock: one My strategy alert per stock and side per session, a later signal
  joins it (one lane log row naming that idea, no new idea or alert).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from ideas import alert_budget
from ideas.alerts import service
from ideas.clock import IST
from ideas.ideas.option_lane import check, contract as pick_contract, fire, record
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from ideas.ideas.store import IdeaStore

DAY = date(2026, 11, 9)
CLOSE = datetime(2026, 11, 9, 15, 15, tzinfo=IST)          # the 45-minute candle that closes at 15:15 IST
TATA = Contract("TATAPOWER26NOV360CE", 4242, "TATAPOWER", date(2026, 11, 24), 360.0, "CE", 1350, 0.05, "NFO")
TATA_PE = Contract("TATAPOWER26NOV350PE", 4243, "TATAPOWER", date(2026, 11, 24), 350.0, "PE", 1350, 0.05, "NFO")
HELD = SimpleNamespace(holds_overnight=True, holds_to_next_open=False, hold_sessions=2,
                       exit_session=lambda day: date(2026, 11, 11))


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _trigger(family: str, side: str = "CE", at: datetime = CLOSE, spot: float = 365.0, invalidation: float = 325.0):
    return fire.Trigger(f"t-{family}-{side}-{at:%H%M}", "TATAPOWER", side, family, fire.MY_STRATEGY, None, at, spot,
                        invalidation, "No edge")


def _alerted(trigger, contract=TATA, entry=9.6) -> record.Decision:
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": entry, "oi_lots": 2300, "half_spread_pct": 0.26})
    return record.Decision(trigger, record.ALERTED, "Alert sent", trigger.bar_close_at + timedelta(seconds=10), 0.1,
                           contract=contract, verdict=verdict, entry=entry, stop=round(entry * 0.825, 1),
                           targets=(round(entry * 1.2, 1),))


def test_c_a_far_backstop_row_never_gets_a_one_tick_stop_or_a_doubled_target():
    """The live idea: TATAPOWER 360 CE, ask 9.6, 20 ATR backstop. Old code: stop 0.05, T1 19.15."""
    levels, targets = pick_contract.levels(_trigger("MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS"), TATA, 9.6, CLOSE + timedelta(seconds=10),
                                           load_params(), HELD)
    assert levels.stop == 7.9, "the rule's premium floor (17.5 % below 9.6, down to the tick)"
    assert targets[0] == 11.3 and targets[0] < 1.5 * levels.entry


def test_d_a_second_my_strategy_signal_on_the_same_stock_and_side_joins_the_first_alert(store):
    first = record.record(store, _alerted(_trigger("MY_EMA_9_20_30_BREAKOUT", at=CLOSE - timedelta(minutes=90))))
    again = record.record(store, _alerted(_trigger("MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS")))
    twin = record.record(store, _alerted(_trigger("MY_STOCK_EMA_9_20_45_HOLD_3_SESSIONS")))
    other_side = record.record(store, _alerted(_trigger("MY_EMA_9_20_45_BREAKDOWN", side="PE"), contract=TATA_PE))
    assert first["state"] == record.ALERTED and other_side["state"] == record.ALERTED
    assert again["state"] == twin["state"] == record.SAME_SIDE, "old code: two more NEW_IDEA alerts for TATAPOWER CE"
    assert again["idea_id"] == first["idea_id"] and again["inbox"] is None
    with store.connect() as conn:
        ideas = conn.execute("SELECT COUNT(*) FROM option_lane_log WHERE state='ALERTED'").fetchone()[0]
        joined = conn.execute("SELECT idea_id, words FROM option_lane_log WHERE failed_check='same_side'").fetchall()
    assert ideas == 2 and len(joined) == 2
    assert all(r[0] == first["idea_id"] and "Joins today's TATAPOWER CE" in r[1] for r in joined)
    # a joined signal is decided: the next close never decides it again
    assert "t-MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS-CE-1515" in record.decided_ids(store, DAY.isoformat())


def test_a_an_options_lane_idea_is_not_alerted_again_as_ready_to_take(store):
    now = CLOSE + timedelta(seconds=40)
    lane_row = {"event_id": "ev-lane", "payload": {"idea_id": "I-LANE", "option_lane": {"state": "ALERTED"}},
                "desk_action": "TAKE"}
    other_row = {"event_id": "ev-other", "payload": {"idea_id": "I-OTHER"}, "desk_action": "TAKE"}
    one_pass = {"confirm_passes": 1, "confirm_seconds": 0.0, "confirm_lane": True, "error": None}
    with store.connect() as conn:   # T-3549: the Desk's lifecycle pass sends the READY alerts (one pass here)
        counts = service.lifecycle_in(conn, [(lane_row, "take"), (other_row, "take")], now, cfg=one_pass)
        ready = service.ready_alerts(conn, DAY.isoformat())
    assert set(ready) == {"I-OTHER"}, "old code: a READY_TO_TAKE for the lane idea too"
    assert counts == {"READY": 1}


def test_d_the_lane_check_counts_a_joined_signal_apart_never_as_a_miss():
    from backtest.sandbox import lane_check
    row = {"state": record.SAME_SIDE, "delay_s": 10.0, "fired_at": CLOSE.isoformat(), "tape": "BARS",
           "check": {"passed": True, "failed_check": None, "words": "Joins today's TATAPOWER CE My strategy alert"}}
    judged = lane_check.judge_trigger({"bar_close_at": CLOSE}, [row], {}, set(), 30.0)
    assert judged["status"] == lane_check.SAME_SIDE, "old code: MISSED (a failed day)"
    assert lane_check.verdict([judged], [], [], 0, False, 10.0, 30.0)["same_side"] == 1


@pytest.mark.parametrize("event", ["TIME_EXIT", "STOP_TRAILED", "STOP_HIT", "TRAILING_STOP_HIT", "TARGET_1_HIT",
                                   "TARGET_2_HIT", "NOT_OFFERED"])
def test_b_the_lifecycle_of_an_idea_you_do_not_hold_is_info(event):
    cfg = alert_budget.load_config()
    row = {"event_type": event, "category": "OPTION_IDEA", "idea_id": "I-SIM", "position_id": None}
    assert alert_budget.tier_of(row, cfg) == alert_budget.INFO
