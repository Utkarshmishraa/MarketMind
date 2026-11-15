"""User 8 Oct 2026 (market expert panel Q3, DECISION-LEDGER ~22:00): a hit flash stop CLOSES the flash idea with its
loss recorded; a positional follow-up is a SEPARATE new idea (own id, entry, stop, target, gates, approval), behind
ideas.yaml equity.positional_followup_on_flash_stop (default false). convert_on_flash_stop stays false.

Synthetic bars and contexts only (SIMULATED test data); nothing reaches Kite or places orders."""
from backtest.core import live_verdict
from datetime import date, datetime, time, timedelta

from ideas.ideas import backtest_gate, risk_gate
from shared.contracts import risk_rules
from shared.contracts.daily_context import DailyContext
from ideas.ideas.lifecycle import (FOLLOWUP_FAMILY, close_session_equity, open_idea, positional_followup,
                                          positional_followup_at_time_limit, step_equity)
from ideas.ideas.messages import render
from shared.contracts.ideas_params import load_params
from ideas.ideas.policy import apply_notification_budget
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import simulate_equity

PARAMS = load_params()
ON = dict(PARAMS, equity=dict(PARAMS["equity"], positional_followup_on_flash_stop=True))
DAY = date(2026, 9, 30)


def ctx(**overrides) -> DailyContext:
    # trend intact for a BUY: price > EMA50, EMA20 > EMA50 > EMA200, price > LL20
    base = dict(symbol="M", session=date(2026, 9, 29), open=340, high=345, low=338, close=342.75, volume=1000,
                ema9=340, ema20=329.5, ema50=310.1, ema200=251.7, rsi=60, atr=13.85, macd_hist=1, volume_ratio=1.0,
                avg_volume20=1000, turnover_cr=50, hh20=350.95, hh50=350.95, hh252=350.95, ll20=301.1, ll50=290,
                low3=330, high3=345, ret20=0.05, sessions=300)
    base.update(overrides)
    return DailyContext(**base)


BROKEN = dict(ema20=300.0)   # EMA20 below EMA50: daily trend not intact


def bar(n: int, o, h, l, c, day=DAY) -> Bar:
    return Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=15 * n), o, h, l, c, 1)


def flash(idea_id="e1", entry_hour=10) -> object:
    return open_idea(idea_id=idea_id, kind="EQUITY", symbol="M", side="BUY", family="PULLBACK", horizon="FLASH",
                     entry=346.85, entry_at=datetime(2026, 9, 23, entry_hour, 0, tzinfo=IST), stop=326.2,
                     targets=[357.15], reasons=["r"], opened_session=date(2026, 9, 23), score=70.0)


STOP_BAR = bar(5, 330, 331, 324, 325)   # trades through the 326.20 stop, closes 325 (above LL20 / EMA50)


def stopped(params, prev=None, idea_id="e1", stop_bar=STOP_BAR):
    idea = flash(idea_id)
    events = step_equity(idea, stop_bar, 15, prev or ctx(), params)
    return idea, events


def test_stop_hit_closes_flash_with_loss_and_no_stop_moved():
    for params in (PARAMS, ON):   # the follow-up switch never changes the flash idea itself
        idea, events = stopped(params)
        assert [e.type for e in events] == ["STOP_HIT"] and idea.status == "CLOSED"
        assert idea.horizon == "FLASH" and idea.stop == 326.2 and idea.targets == [357.15]
        assert events[0].price == 326.2 and events[0].detail["return_pct"] == -5.95
        assert idea.realised_legs == [{"horizon": "FLASH", "entry": 346.85, "exit": 326.2, "return_pct": -5.95}]
        assert not any(e.type == "CONVERTED" for e in idea.events)


def test_shipped_config_keeps_conversion_off_and_followup_off():
    assert PARAMS["equity"]["convert_on_flash_stop"] is False
    assert PARAMS["equity"]["positional_followup_on_flash_stop"] is False
    # the old CONVERTED-at-stop path is unreachable with convert_on_flash_stop false, whatever the follow-up switch
    for params in (PARAMS, ON):
        idea, events = stopped(params)
        assert events[0].type == "STOP_HIT" and all(e.type != "CONVERTED" for e in idea.events)


def test_followup_only_when_switch_on_and_trend_intact():
    idea, _ = stopped(PARAMS)
    assert positional_followup(idea, STOP_BAR, 15, ctx(), PARAMS) is None              # switch off (default)
    idea, _ = stopped(ON, prev=ctx(**BROKEN))
    assert positional_followup(idea, STOP_BAR, 15, ctx(**BROKEN), ON) is None          # trend broken
    idea, _ = stopped(ON)
    follow = positional_followup(idea, STOP_BAR, 15, ctx(), ON)
    assert follow is not None
    # not after a target, nor on an idea that is still active
    won = flash()
    step_equity(won, bar(5, 350, 358, 349, 357), 15, ctx(), ON)
    assert won.events[-1].type == "TARGET_HIT" and positional_followup(won, STOP_BAR, 15, ctx(), ON) is None
    assert positional_followup(flash(), STOP_BAR, 15, ctx(), ON) is None


def test_followup_is_a_new_idea_with_its_own_levels_and_link():
    idea, events = stopped(ON)
    follow = positional_followup(idea, STOP_BAR, 15, ctx(), ON)
    assert follow.idea_id != idea.idea_id and follow.follows_idea_id == idea.idea_id
    assert follow.horizon == "SHORT_TERM" and follow.family == FOLLOWUP_FAMILY and follow.status == "ACTIVE"
    # own entry: the close of the stop bar (the next known price), not the old stop price
    assert follow.entry == 325 and follow.entry != idea.stop
    assert follow.entry_at == STOP_BAR.ts + timedelta(minutes=15) and follow.opened_session == DAY
    assert follow.stop == 301.1 and follow.targets == [355.8] and follow.stop < follow.entry < follow.targets[0]
    assert [e.type for e in follow.events] == ["NEW_IDEA"]
    d = follow.events[0].detail
    assert d["follows_idea_id"] == "e1" and d["flash_loss_pct"] == -5.95 and d["flash_stop"] == 326.2
    assert follow.realised_legs == []     # the flash loss stays in the flash idea's own record
    assert idea.status == "CLOSED" and idea.realised_legs[0]["return_pct"] == -5.95
    # deterministic: re-simulating the same bars gives the same id (one live record, not one per pass)
    again, _ = stopped(ON)
    assert positional_followup(again, STOP_BAR, 15, ctx(), ON).idea_id == follow.idea_id


def test_followup_card_wording_is_a_new_decision_never_an_update():
    idea, events = stopped(ON)
    follow = positional_followup(idea, STOP_BAR, 15, ctx(), ON)
    text = render(follow, follow.events[0])
    assert "New positional idea after the Flash idea stopped out (loss recorded -5.95%)" in text
    assert "new trade decision" in text and "its plan stop has already been hit" in text
    assert "Updated stop loss" not in text and "converting" not in text.lower() and "Updated target" not in text
    assert "₹325" in text and "₹301.10" in text and "₹355.80" in text
    stop_text = render(idea, events[0])
    assert "hit stop loss" in stop_text and "Idea closed" in stop_text and "Updated" not in stop_text


def test_followup_goes_through_gates_independently():
    # risk gate: the flash entry (10:00) passes the equity cut-off; a follow-up opened at 15:15 fails it on its own
    config = risk_rules.load_config()[0]
    late_bar = bar(23, 330, 331, 324, 325)   # 15:00-15:15 bar; follow-up entry at 15:15 IST (T-874: at the CAS continuous close, outside the session)
    idea, _ = stopped(ON, stop_bar=late_bar)
    follow = positional_followup(idea, late_bar, 15, ctx(), ON)

    def verdict(i):
        e = i.events[0]
        return risk_gate.evaluate({"idea_id": i.idea_id, "event_type": e.type, "kind": i.kind, "entry": e.price,
                                   "stop": e.detail["stop"], "targets": e.detail["targets"], "contract": None,
                                   "at": e.at.isoformat()}, {}, config)

    flash_checks = {c["name"]: c["status"] for c in verdict(flash()).get("checks", [])}
    follow_result = verdict(follow)
    follow_checks = {c["name"]: c["status"] for c in follow_result["checks"]}
    assert follow_checks["last_entry_time"] == "FAIL" and follow_result["verdict"] == "BLOCK"
    assert flash_checks.get("last_entry_time") != "FAIL"
    # backtest gate: the follow-up family is not mapped in strategies.yaml (untested rule) -> HOLD on its own reason
    from backtest.core import gate_store
    gate_cfg = {"gate": backtest_gate.load_settings()["gate"], "library": gate_store.load_strategies()}
    follow_v = live_verdict.evaluate(backtest_gate._idea_dict(follow), backtest_gate._event_dict(follow.events[0]),
                                      {}, {}, gate_cfg)
    flash_v = live_verdict.evaluate(backtest_gate._idea_dict(idea), backtest_gate._event_dict(idea.events[0]),
                                     {}, {}, gate_cfg)
    assert "UNMAPPED_FAMILY" in {r["code"] for r in follow_v["reasons"]} and follow_v["verdict"] != "ELIGIBLE"
    assert "UNMAPPED_FAMILY" not in {r["code"] for r in flash_v["reasons"]}
    # notification rules: the follow-up takes its own budget slot and its own min-score test
    full = [open_idea(idea_id=f"b{n}", kind="EQUITY", symbol=f"S{n}", side="BUY", family="BREAKOUT", horizon="FLASH",
                      entry=100, entry_at=datetime(2026, 9, 30, 9, 30 + n, tzinfo=IST), stop=95, targets=[105],
                      reasons=["r"], opened_session=DAY, score=90.0)
            for n in range(PARAMS["notifications"]["equity_per_side_per_session"])]
    limited = {**PARAMS, "notifications": {**PARAMS["notifications"], "equity_count_limits": True}}   # the old cap
    apply_notification_budget(full + [follow], limited)
    assert follow.notify is False and follow.silent_reasons["*"]["reason"] == "session_budget"
    alone = positional_followup(stopped(ON)[0], STOP_BAR, 15, ctx(), ON)
    apply_notification_budget([alone], PARAMS)
    assert alone.notify is True


def test_simulate_equity_wires_the_followup():
    from ideas.ideas import simulate as sim
    prev = ctx(session=date(2026, 9, 29))
    def trigger(setup, bars, params, minutes):
        class Hit:
            entry, bar, level, volume_pace = 346.85, bars[0], None, None
        return Hit()

    class Setup:
        side, family, reasons, score = "BUY", "PULLBACK", ("r",), 70.0

    originals = (sim.find_setups, sim.find_trigger, sim.flash_levels, sim.session_close_at)
    sim.find_setups = lambda p, params: [Setup()]
    sim.find_trigger = trigger
    sim.flash_levels = lambda side, entry, prev, params: (357.15, 326.2)
    sim.session_close_at = lambda s: datetime.combine(s, time(15, 35), IST)
    bars = [bar(1, 346, 347, 345, 346.85), STOP_BAR, bar(6, 325, 327, 322, 326)]
    try:
        off = sim.simulate_equity("M", [], bars, 15, [DAY], PARAMS, contexts=[prev])
        on = sim.simulate_equity("M", [], bars, 15, [DAY], ON, contexts=[prev])
        broken = sim.simulate_equity("M", [], bars, 15, [DAY], ON, contexts=[ctx(session=date(2026, 9, 29), **BROKEN)])
    finally:
        sim.find_setups, sim.find_trigger, sim.flash_levels, sim.session_close_at = originals
    assert [(i.horizon, i.status) for i in off] == [("FLASH", "CLOSED")]
    assert [(i.horizon, i.status) for i in broken] == [("FLASH", "CLOSED")]
    assert [i.horizon for i in on] == ["FLASH", "SHORT_TERM"]
    flash_idea, follow = on
    assert flash_idea.events[-1].type == "STOP_HIT" and follow.follows_idea_id == flash_idea.idea_id
    assert follow.events[0].detail["evidence"]["entry"] == 325
    assert follow.status == "ACTIVE"     # 322 low in the next bar stays above its own 301.10 stop


# User 9 Oct 2026: the flash time limit gets the same split as the stop breach -- the flash idea closes with TIME_EXIT
# (result recorded); a positional follow-up is a separate new idea behind the same switch.
LIMIT_AT = datetime(2026, 10, 7, 15, 35, tzinfo=IST)


def at_limit(params, today=None):
    idea = flash()
    today = today or ctx(session=date(2026, 10, 7), close=345.0)
    events = []
    for _ in range(params["equity"]["flash"]["max_sessions"]):
        events = close_session_equity(idea, today, LIMIT_AT, params) or events
    return idea, events, today


def test_time_limit_closes_flash_with_result_recorded_never_converts_by_default():
    for params in (PARAMS, ON):   # the follow-up switch never changes the flash idea itself
        idea, events, _ = at_limit(params)
        assert [e.type for e in events] == ["TIME_EXIT"] and idea.status == "CLOSED" and idea.horizon == "FLASH"
        assert events[0].detail["reason"] == "FLASH_TIME_LIMIT" and events[0].price == 345.0
        assert events[0].detail["return_pct"] == -0.53 and idea.stop == 326.2 and idea.targets == [357.15]
        assert idea.realised_legs == [{"horizon": "FLASH", "entry": 346.85, "exit": 345.0, "return_pct": -0.53}]
        assert all(e.type != "CONVERTED" for e in idea.events)


def test_time_limit_legacy_conversion_only_behind_the_legacy_switch():
    legacy = dict(PARAMS, equity=dict(PARAMS["equity"], convert_on_flash_stop=True))
    idea, events, _ = at_limit(legacy)
    assert events[0].type == "CONVERTED" and events[0].detail["reason"] == "FLASH_TIME_LIMIT"


def test_time_limit_followup_only_when_switch_on_and_trend_intact():
    idea, _, today = at_limit(PARAMS)
    assert positional_followup_at_time_limit(idea, today, LIMIT_AT, PARAMS) is None          # switch off (default)
    broken = ctx(session=date(2026, 10, 7), close=345.0, **BROKEN)
    idea, _, _ = at_limit(ON, today=broken)
    assert positional_followup_at_time_limit(idea, broken, LIMIT_AT, ON) is None             # trend broken
    stop_idea, _ = stopped(ON)                                                                 # wrong exit type
    assert positional_followup_at_time_limit(stop_idea, today, LIMIT_AT, ON) is None
    idea, _, today = at_limit(ON)
    assert positional_followup(idea, STOP_BAR, 15, ctx(), ON) is None                         # stop path ignores it
    follow = positional_followup_at_time_limit(idea, today, LIMIT_AT, ON)
    assert follow.idea_id != idea.idea_id and follow.follows_idea_id == idea.idea_id
    assert follow.horizon == "SHORT_TERM" and follow.family == FOLLOWUP_FAMILY and follow.status == "ACTIVE"
    assert follow.entry == 345.0 and follow.entry_at == LIMIT_AT and follow.opened_session == date(2026, 10, 7)
    assert follow.stop < follow.entry < follow.targets[0] and follow.realised_legs == []
    d = follow.events[0].detail
    assert d["flash_exit"] == "TIME_EXIT" and d["flash_exit_price"] == 345.0 and d["flash_stop"] == 326.2
    text = render(follow, follow.events[0])
    assert "after the Flash idea reached its time limit (result recorded -0.53%)" in text
    assert "closed at its time limit ₹345" in text and "stopped out" not in text and "Updated" not in text


def test_simulate_equity_time_limit_closes_and_wires_the_followup():
    from ideas.ideas import simulate as sim
    days = [date(2026, 9, 30) + timedelta(days=n) for n in range(PARAMS["equity"]["flash"]["max_sessions"])]
    contexts = [ctx(session=date(2026, 9, 29))] + [ctx(session=d, close=345.0) for d in days]

    class Hit:
        entry, level, volume_pace = 346.85, None, None

    class Setup:
        side, family, reasons, score = "BUY", "PULLBACK", ("r",), 70.0

    def trigger(setup, bars, params, minutes):
        hit = Hit()
        hit.bar = bars[0]
        return hit

    originals = (sim.find_setups, sim.find_trigger, sim.flash_levels, sim.session_close_at)
    sim.find_setups = lambda p, params: [Setup()]
    sim.find_trigger = trigger
    sim.flash_levels = lambda side, entry, prev, params: (357.15, 326.2)
    sim.session_close_at = lambda s: datetime.combine(s, time(15, 35), IST)
    bars = [bar(1, 346, 347, 345, 346.85, day=d) for d in days]   # never touches stop or target
    try:
        off = sim.simulate_equity("M", [], bars, 15, days, PARAMS, contexts=contexts)
        on = sim.simulate_equity("M", [], bars, 15, days, ON, contexts=contexts)
    finally:
        sim.find_setups, sim.find_trigger, sim.flash_levels, sim.session_close_at = originals
    assert [(i.horizon, i.status) for i in off] == [("FLASH", "CLOSED")]
    assert off[0].events[-1].type == "TIME_EXIT" and off[0].events[-1].detail["reason"] == "FLASH_TIME_LIMIT"
    assert all(e.type != "CONVERTED" for e in off[0].events)
    assert [(i.horizon, i.status) for i in on] == [("FLASH", "CLOSED"), ("SHORT_TERM", "ACTIVE")]
    assert on[1].follows_idea_id == on[0].idea_id and on[1].events[0].detail["evidence"]["entry"] == 345.0
