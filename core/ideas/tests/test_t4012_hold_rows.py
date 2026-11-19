"""T-4012 item 3 (19 Nov 2026 scorecard: 16 stock calls sent under BOTH hold-2 and hold-3 on 9 Nov, a Rs 0.05 stop, one winner
counted twice): the committed hold rows of config/my_strategies.yaml price the rule's premium floor stop (never one tick)
and the second hold rule on the same stock and side joins the first alert, both rule names on its card. Fixed instants,
SIMULATED contracts; a real ideas store and the REAL setups file."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ideas.clock import IST
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import agree, check, contract as pick_contract, fire, record
from ideas.ideas.store import IdeaStore
from shared.contracts.ideas_params import load_params
from shared.contracts.option_contract import Contract

CLOSE = datetime(2026, 11, 9, 15, 15, tzinfo=IST)
TATA = Contract("TATAPOWER26NOV360CE", 4242, "TATAPOWER", date(2026, 11, 24), 360.0, "CE", 1350, 0.05, "NFO")
HOLD_ROWS = ("stock-ema-9-20-45-hold-2-sessions", "stock-ema-9-20-45-hold-3-sessions")


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _rows():
    settings = my_strategies.load()
    by_id = {s.id: s for s in settings.strategies}
    return settings, [by_id[i] for i in HOLD_ROWS]


def _trigger(strategy):
    return fire.Trigger(f"t-{strategy.family}", "TATAPOWER", "CE", strategy.family, fire.MY_STRATEGY, None, CLOSE, 365.0,
                        325.0, "No edge")


def _alerted(trigger, strategy, entry=9.6):
    priced = pick_contract.levels(trigger, TATA, entry, CLOSE + timedelta(seconds=10), load_params(), strategy)
    levels, targets = priced
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": entry, "oi_lots": 2300, "half_spread_pct": 0.26})
    return record.Decision(trigger, record.ALERTED, "Alert sent", CLOSE + timedelta(seconds=10), 0.1, contract=TATA,
                           verdict=verdict, entry=levels.entry, stop=levels.stop, targets=tuple(targets), strategy=strategy)


def test_the_two_committed_hold_rows_price_the_premium_floor_stop_not_one_tick():
    _, rows = _rows()
    for strategy in rows:
        assert strategy.holds_overnight and strategy.hold_sessions in (2, 3)
        d = _alerted(_trigger(strategy), strategy)
        assert d.stop == 7.9 and d.targets[0] < 1.5 * d.entry, "old code: stop 0.05, T1 about twice the entry"


def test_a_stock_call_under_both_hold_rules_is_one_alert_with_both_rule_names(store):
    settings, (hold2, hold3) = _rows()
    first = record.record(store, _alerted(_trigger(hold2), hold2))
    twin = record.record(store, _alerted(_trigger(hold3), hold3))
    assert first["state"] == record.ALERTED and twin["state"] == record.SAME_SIDE and twin["idea_id"] == first["idea_id"]
    with store.connect() as conn:
        alerted = conn.execute("SELECT COUNT(*) FROM option_lane_log WHERE state='ALERTED'").fetchone()[0]
    assert alerted == 1
    names = agree.agreeing(store, "2026-11-09")[first["idea_id"]]
    assert names == [hold2.name, hold3.name]
