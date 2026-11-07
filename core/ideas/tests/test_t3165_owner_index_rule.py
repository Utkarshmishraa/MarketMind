"""T-3165 (owner 7 Nov 2026): the owner's index rule live. A plan held for sessions on the true monthly, read from the closed day and closed week.

Old code: a live row could only be same-day or next-open, on the route's nearest expiry, with no day or week trend; a second signal opened a second
position; a card counted down to a plan exit the plan did not have. Fixed clock and mocked bars; nothing reads the network. Never an order."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import yaml

from backtest import alert_filter as af
from ideas import premarket_plan as pp
from ideas.ideas import card_readiness, messages, my_strategies as my, own_levels
from ideas.ideas.lifecycle import HOLD_UNTIL, holds_overnight, plan_exit_today
from ideas.ideas.params import load_params
from ideas.ideas.series import Bar
from ideas.ideas.service import idea_from_stored
from ideas.tests.test_signal_router import cfg_file, no_gate_block  # noqa: F401 - fixtures
from ideas.tests.test_t3144_my_strategies import REAL, accept, at, make, route_signal, strategy_raw

TUE = date(2026, 10, 6)
THU = date(2026, 10, 8)


def closes(day: date, count: int, step: float) -> list[tuple[date, float]]:
    """``count`` weekday closes up to the session before ``day``, moving ``step`` a session."""
    out, price, cur = [], 1000.0, day - timedelta(days=1)
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur)
        cur -= timedelta(days=1)
    return [(d, price + i * step) for i, d in enumerate(reversed(out))]


def facts(direction: int, closed_days, when=None) -> af.IdeaFacts:
    return af.IdeaFacts(idea_id="i", symbol="NIFTY", direction=direction, at=when or at(TUE, "14:30"), is_index=True, closed_days=closed_days)


TREND = {"enabled": True, "average": "EMA", "fast": 9, "slow": 20}


def condition(direction: int, closed_days) -> dict:
    view = af._Known("NIFTY", [], at(TUE, "14:30"), {})
    return af._day_week_condition(view, facts(direction, closed_days), TREND)


def test_calls_only_when_the_closed_day_and_week_both_rise_puts_only_when_both_fall():
    rising, falling = closes(TUE, 200, 1.0), closes(TUE, 200, -1.0)
    assert condition(1, rising)["state"] == af.PASS and condition(-1, rising)["state"] == af.FAIL
    assert condition(-1, falling)["state"] == af.PASS and condition(1, falling)["state"] == af.FAIL


def test_weeks_up_and_days_down_is_no_trade_either_way():
    both = closes(TUE, 200, 1.0)
    bent = both[:-6] + [(d, both[-7][1] - 40.0 * (i + 1)) for i, (d, _) in enumerate(both[-6:])]   # this and last week's fall: the weeks still rise
    assert af.closed_day_week_trend(bent, TUE, TREND) == 0
    assert condition(1, bent)["state"] == condition(-1, bent)["state"] == af.FAIL


def test_nothing_of_today_or_of_this_week_is_read():
    held = closes(TUE, 200, 1.0)
    assert af.closed_day_week_trend(held + [(TUE, 1.0)], TUE, TREND) == af.closed_day_week_trend(held, TUE, TREND) == 1   # today's crash is not read
    friday = date(2026, 10, 9)
    week = closes(friday, 200, 1.0)
    crashed = week[:-4] + [(d, 1.0) for d, _ in week[-4:]]   # Monday to Thursday of the week still open on Friday: the days turn, the weeks do not
    assert af.closed_day_week_trend(crashed, friday, TREND) == 0   # with the open week read as a candle this would be -1


def test_too_few_candles_or_a_missing_last_session_is_no_data_never_a_pass():
    assert condition(1, closes(TUE, 10, 1.0))["state"] == af.NO_DATA
    assert condition(1, closes(TUE, 200, 1.0)[:-1])["state"] == af.NO_DATA   # yesterday's day candle not stored yet
    assert condition(1, [])["state"] == af.NO_DATA


def test_a_day_the_session_owner_cannot_verify_fails_closed(monkeypatch):
    monkeypatch.setattr(af.shared.session, "session_of", lambda *_: None)
    assert condition(1, closes(TUE, 200, 1.0))["state"] == af.NO_DATA


def test_the_real_rows_one_each_way_on_each_index_with_their_measured_result():
    rows = {s.id: s for s in my.load(REAL).strategies}
    held = {k: s for k, s in rows.items() if s.hold_sessions and s.universe != "stock"}
    assert sorted(held) == ["banknifty-trend-calls-2-sessions", "banknifty-trend-puts-2-sessions", "nifty-trend-calls-2-sessions", "nifty-trend-puts-2-sessions"]
    for s in held.values():
        assert s.enabled and s.contract == my.MONTHLY and s.hold_sessions == 2 and s.config["extras"]["day_week_trend"]["enabled"]
        assert "does not beat luck" in s.evidence and "upper bound" in s.evidence and "new contract" in s.live_note
    same_day = {k: s for k, s in rows.items() if k.endswith("same-day")}
    assert len(same_day) == 4
    for s in same_day.values():
        assert s.enabled and s.contract is None and not s.holds_overnight and "upper bound" in s.evidence
    assert {s.direction for s in held.values()} == {1, -1} and {next(iter(s.watchlist)) for s in held.values()} == {"NIFTY", "BANKNIFTY"}


@pytest.mark.parametrize("raw, words", [(strategy_raw(config={"hold": {"horizon": "sessions", "sessions": 5}}), "2 or 3 sessions"),
                                        (strategy_raw(contract="weekly"), "contract: monthly")])
def test_a_live_row_cannot_hold_longer_than_the_rule_or_name_another_contract(raw, words):
    with pytest.raises(ValueError, match=words):
        my._strategy(raw)


def held_strategy(sessions=2, **over) -> my.Strategy:
    return my._strategy(strategy_raw(config={"hold": {"horizon": "sessions", "sessions": sessions}}, **over))


def test_the_exit_session_counts_real_sessions_past_a_weekend():
    assert held_strategy().exit_session(TUE) == THU
    assert held_strategy(sessions=3).exit_session(TUE) == date(2026, 10, 9)
    assert held_strategy().exit_session(date(2026, 10, 9)) == date(2026, 10, 13)   # Friday: Monday, Tuesday


def contract(expiry: date):
    return SimpleNamespace(expiry=expiry, underlying="NIFTY")


def test_the_monthly_row_takes_the_months_last_expiry_past_its_exit_the_same_day_row_keeps_the_nearest():
    book = [contract(d) for d in (date(2026, 11, 3), date(2026, 11, 10), date(2026, 11, 24), date(2026, 12, 1), date(2026, 12, 29))]
    monthly = held_strategy(contract="monthly")
    assert {c.expiry for c in my.contracts_for(monthly, book, date(2026, 11, 2))} == {date(2026, 11, 24), date(2026, 12, 29)}
    # the exit falls on the month's last expiry: the next month's
    assert {c.expiry for c in my.contracts_for(monthly, book, date(2026, 11, 20))} == {date(2026, 12, 29)}
    assert my.contracts_for(my._strategy(strategy_raw()), book, date(2026, 11, 2)) == book


@pytest.fixture
def mine_held(tmp_path, monkeypatch):
    path = tmp_path / "my.yaml"
    data = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    data["strategies"] = [strategy_raw(config={"hold": {"horizon": "sessions", "sessions": 2}})]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setenv(my.CONFIG_ENV, str(path))


def opened(tmp_path, cfg_file, monkeypatch):  # noqa: F811
    h = make(tmp_path, cfg_file, monkeypatch, at(TUE, "10:31"))
    accept(h, route_signal())
    return h, idea_from_stored(h.live.own_levels_open()[0])


def test_a_held_idea_passes_each_plan_exit_and_closes_at_its_last_sessions_plan_exit(tmp_path, cfg_file, no_gate_block, mine_held, monkeypatch):  # noqa: F811
    _, idea = opened(tmp_path, cfg_file, monkeypatch)
    assert idea.exit_state[HOLD_UNTIL] == THU.isoformat()
    entry, stop = idea.entry, idea.stop
    params = load_params()
    for day in (TUE, date(2026, 10, 7)):   # old: closed at Tuesday's plan exit
        late = at(day, "15:10")
        assert own_levels.advance(idea, [Bar(late, entry, entry + 1, stop + 1, entry, 100)], 5, late + timedelta(minutes=5), params, (), None) == []
        assert idea.status == "ACTIVE"
    last = at(THU, "15:10")
    events = own_levels.advance(idea, [Bar(last, entry, entry + 2, stop + 1, entry + 5, 100)], 5, last + timedelta(minutes=5), params, (), None)
    assert idea.status == "CLOSED" and [e.type for e in events] == ["TIME_EXIT"] and events[0].price == entry + 5
    words = messages.render(idea, events[0])
    assert "new contract" in words and "your own call" in words and "not carried" not in words


def test_a_held_idea_keeps_its_stop(tmp_path, cfg_file, no_gate_block, mine_held, monkeypatch):  # noqa: F811
    _, idea = opened(tmp_path, cfg_file, monkeypatch)
    bar_at = at(date(2026, 10, 7), "10:00")
    events = own_levels.advance(idea, [Bar(bar_at, idea.entry, idea.entry, idea.stop - 1, idea.stop - 1, 100)], 5, bar_at + timedelta(minutes=5), load_params(), (), None)
    assert idea.status == "CLOSED" and events[0].type == "STOP_HIT"


def test_one_position_at_a_time_then_a_new_contract_after_the_exit(tmp_path, cfg_file, no_gate_block, mine_held, monkeypatch):  # noqa: F811
    h, idea = opened(tmp_path, cfg_file, monkeypatch)
    assert h.live.family_holds("MY_TEST", "NIFTY") is True
    assert h.live.family_holds("MY_TEST", "BANKNIFTY") is False and h.live.family_holds("MY_OTHER", "NIFTY") is False
    again = accept(h, route_signal(signal_id="cd" * 16))
    assert again["status"] == "blocked" and again["reason"].startswith("HELD:")
    with h.live.connect() as conn:
        conn.execute("UPDATE ideas SET status='CLOSED' WHERE idea_id=?", (idea.idea_id,))
    assert h.live.family_holds("MY_TEST", "NIFTY") is False


def test_no_card_counts_down_to_a_plan_exit_the_plan_does_not_have():
    state = {HOLD_UNTIL: THU.isoformat()}
    assert holds_overnight(state) and plan_exit_today(state, TUE) is False and plan_exit_today(state, THU) is True
    assert plan_exit_today({}, TUE) is True
    assert card_readiness.plan_exit_today is plan_exit_today


def test_gift_niftys_read_stands_beside_an_idea_held_for_sessions():
    row = {"idea_id": "i1", "symbol": "NIFTY", "opened_session": TUE.isoformat(), "exit_state": {HOLD_UNTIL: THU.isoformat()}, "contract": {"label": "NIFTY 24500 PE", "option_type": "PE"}}
    block = pp.held_overnight_block([row], {"status": "OK", "implied_gap_pct": 0.5, "target_session": "2026-10-07", "label": "RESEARCH"})
    assert block["rows"][0]["gap_side"] == "against" and f"held to {THU.isoformat()}" in block["rows"][0]["line"]


def test_the_rule_runs_as_a_live_row_at_its_one_candle(tmp_path):
    raw = yaml.safe_load(REAL.read_text(encoding="utf-8"))
    row = next(r for r in raw["strategies"] if r["id"] == "nifty-trend-calls-2-sessions")
    strategy = my._strategy(row)
    assert strategy.config["ema"]["mode"] == "off"
    day = date(2026, 11, 3)
    bars = [Bar(at(day, "09:15") + timedelta(minutes=i), 100.0, 101.0, 99.0, 100.0, 0) for i in range(350)]
    prior = [Bar(at(day - timedelta(days=d), "15:15"), 100.0, 101.0, 99.0, 100.0, 0) for d in range(1, 22) if (day - timedelta(days=d)).weekday() < 5]
    series = sorted(prior, key=lambda b: b.ts) + bars
    rising = closes(day, 200, 1.0)
    settled = my.Settings(enabled=True, line="line", strategies=(strategy,))
    at_time = at(day, "14:31")
    signals, stats = my.scan(settled, [my.Row("NIFTY", True, series, "2026-11-24", 256265, rising)], None, at_time, {})
    assert [s["side"] for s in signals] == ["CE"] and stats["signals"] == 1
    assert my.scan(settled, [my.Row("NIFTY", True, series, "2026-11-24", 256265, rising)], None, at(day, "14:46"), {})[0] == []   # one candle a day
    falling = closes(day, 200, -1.0)
    assert my.scan(settled, [my.Row("NIFTY", True, series, "2026-11-24", 256265, falling)], None, at_time, {})[0] == []
