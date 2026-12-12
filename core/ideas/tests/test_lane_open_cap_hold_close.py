"""Owner 12 Nov 2026 ("router + premium >= Rs 20, tick <= 0.25 % of premium, hold to close, at most 3 open"): the options
lane's cap of open alerts (option_lane.max_open_alerts, check open_cap, lane log only) and hold to the session close
(option_lane.exit_plan close: the idea's exit, its audit's time exit, its exit line, the replay judge's exit variant).
Fixed instants, mocked bars and quotes on a real ideas store; every price is SIMULATED. Fails on the code before: no
max_open_alerts / exit_plan settings, a 4th open alert reached the Desk, and a lane idea closed at the 15:15 plan exit."""
from __future__ import annotations

import asyncio
import itertools
import json
from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas.clock import IST
from ideas.ideas import my_strategies
from ideas.ideas.lifecycle import HOLD_TO_CLOSE, PLAN_EXIT_REASON, open_idea, plan_exit_time, plan_exit_today, \
    step_option
from ideas.ideas.messages import exit_plan_line
from ideas.ideas.option_lane import check, open_cap, record, runner
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
EXPIRY = date(2026, 11, 24)
CHAIN = [Contract(f"RELIANCE26NOV{k}CE", 1000 + k, "RELIANCE", EXPIRY, float(k), "CE", 500, 0.05, "NFO")
         for k in range(1400, 1560, 20)]
BODY = {"target_session": DAY.isoformat(), "picks": [
    {"symbol": "RELIANCE", "daily_key": "RELIANCE", "types": [
        {"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 1500.0,
         "evidence": {"label": "Not tested yet"}}]}]}
EARLIER = ("RELIANCE26NOV1400CE", "RELIANCE26NOV1420CE", "RELIANCE26NOV1440CE")   # today's 3 earlier lane alerts


def _params() -> dict:
    p = baseline_only(load_params())   # the shipped config: max_open_alerts 3, exit_plan close, quality filters on
    return {**p, "option_lane": {**p["option_lane"], "qualification": {"enabled": False}}}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _earlier_alerts(store, same_minute: bool = False) -> None:
    """Three ALERTED lane log rows at 09:16, 09:17 and 09:18 (entry 30, stop 20, T1 40), as the lane writes them;
    ``same_minute``: all three at 09:16 (T-3362: one bet, one slot of the cap)."""
    with store.connect() as conn:
        for i, name in enumerate(EARLIER):
            at = (OPENED + timedelta(minutes=1 + (0 if same_minute else i))).isoformat()
            conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source,"
                         " family, symbol, side, level, bar_close_at, fired_at, delay_s, work_s, tradingsymbol,"
                         " quote_json, levels_json, idea_id, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         ("LIVE", DAY.isoformat(), f"earlier-{i}", "ALERTED", None, "Alert sent", "watchlist",
                          "INTRADAY_BREAKOUT", "RELIANCE", "CE", 1500.0, at, at, 3.0, 0.1, name, "{}",
                          json.dumps({"entry": 30.0, "stop": 20.0, "targets": [40.0, 45.0]}), f"idea-{i}", f"ev-{i}"))


def _underlying(minutes: int) -> list[Bar]:
    closes = [1495.0] * 5 + [1505.0] * 30
    return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 1000) for i, c in enumerate(closes[:minutes])]


def _contract_bars(minutes: int, low_at: int | None = None) -> list[Bar]:
    """Flat 30 premium bars; ``low_at``: the minute whose bar dips to 19 (through the 20 stop)."""
    return [Bar(OPENED + timedelta(minutes=i), 30.0, 31.0, 19.0 if i == low_at else 29.0, 30.0, 10)
            for i in range(minutes)]


def _run(store, minute: int, stopped: str | None = None):
    at = OPENED + timedelta(minutes=minute, seconds=2)
    ticks = itertools.count()

    async def bars(token, interval, since):
        done = int((at - OPENED).total_seconds() // 60)
        if token == 7:
            return _underlying(done)
        name = next(c.tradingsymbol for c in CHAIN if c.instrument_token == token)
        return _contract_bars(done, low_at=4 if name == stopped else None)

    async def quotes(contracts):
        now = at + timedelta(seconds=3)
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (now - timedelta(seconds=1)).isoformat(),
                                      "leg": {"bidprice": 24.9, "askPrice": 25.2, "openInterest": 150000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)
                for c in contracts}

    async def signals(_at):
        return []
    deps = LaneDeps(params=_capped(_params()), tokens={"RELIANCE": 7}, contracts={"RELIANCE": CHAIN}, index_tokens={},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: BODY, prev_levels=lambda day, roots: {},
                    signals=signals, clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                    recorder=record.StoreRecorder(store), mine=my_strategies.Settings())
    return asyncio.run(runner.run_bar_close(at, deps))


def _capped(params: dict) -> dict:
    """The cap's own mechanics: none is shipped (owner 11 Dec 2026)."""
    return {**params, "option_lane": {**params["option_lane"], "max_open_alerts": 3}}


def _rows(store, sql: str) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute(sql)]


def test_the_shipped_config_holds_to_the_close_with_no_open_cap_and_bad_values_fail_closed():
    cfg = check.settings(load_params())
    assert (cfg["max_open_alerts"], cfg["exit_plan"]) == (None, check.EXIT_CLOSE)
    assert check.hold_settings({}) == (None, check.EXIT_PLAN)          # absent = no cap, the plan exit (as before)
    for bad in ({"max_open_alerts": 0}, {"max_open_alerts": 2.5}, {"max_open_alerts": True}, {"exit_plan": "15:30"}):
        with pytest.raises(check.LaneConfigError):
            check.hold_settings(bad)
    assert check.OPEN_CAP in record.LOG_ONLY_CHECKS


def test_an_alert_is_open_until_its_exit_plan_time_its_stop_or_its_first_target_on_closed_bars():
    fired = OPENED + timedelta(minutes=10, seconds=4)                   # 09:25:04: its first bar is 09:26
    alert = {"fired_at": fired, "stop": 20.0, "t1": 40.0}
    close = OPENED + timedelta(hours=6, minutes=15)                     # an exit plan's end
    flat = [Bar(OPENED + timedelta(minutes=i), 30, 31, 29, 30, 1) for i in range(30)]
    at = OPENED + timedelta(minutes=30)
    assert open_cap.still_open(alert, flat, at, close)
    assert not open_cap.still_open(alert, flat, close, close)             # the exit plan's time closes it
    dip = flat[:15] + [Bar(OPENED + timedelta(minutes=15), 30, 31, 19, 20, 1)] + flat[16:]
    assert not open_cap.still_open(alert, dip, at, close)                # stopped
    assert open_cap.still_open(alert, dip, OPENED + timedelta(minutes=15, seconds=59), close)   # that bar not closed yet
    early = [Bar(OPENED + timedelta(minutes=10), 30, 31, 19, 20, 1)]      # the alert's own minute: not its bar
    assert open_cap.still_open(alert, early, at, close)
    up = [Bar(OPENED + timedelta(minutes=12), 30, 40.5, 29, 40, 1)]       # first target reached
    assert not open_cap.still_open(alert, up, at, close)
    assert open_cap.still_open(alert, None, at, close)                    # bars unreadable: open (fails closed)
    assert open_cap.still_open({**alert, "stop": None}, up, at, close)    # no levels: open


def test_a_fourth_qualified_alert_while_3_are_open_is_refused_open_cap_in_the_lane_log_only(store):
    _earlier_alerts(store)
    (result,) = _run(store, 10)
    assert result.state == record.REFUSED and result.check["failed_check"] == check.OPEN_CAP
    assert result.check["words"] == "Not alerted: 3 lane alerts still open (at most 3 at once)"
    assert result.entry is None   # the decision itself carries no entry
    # T-4012: the levels the alert would have had are kept as a silent refused-paper idea (never an inbox row or an alert)
    (paper,) = _rows(store, "SELECT * FROM ideas")
    assert result.idea_id == paper["idea_id"] and '"lane_refused"' in paper["payload_json"]
    assert _rows(store, "SELECT * FROM notification_inbox WHERE category = 'OPTION_IDEA'") == []   # the stock's watch notice (12 Dec 2026) is the only row
    (row,) = [r for r in _rows(store, "SELECT * FROM option_lane_log") if not r["trigger_id"].startswith("earlier")]
    assert row["failed_check"] == "open_cap" and json.loads(row["quote_json"])["open_cap"] == {"open": 3, "max": 3}


def test_t3362_three_same_minute_same_side_alerts_take_one_slot(store):
    """Old code counted each of three CE alerts written in one minute as a slot: one market move filled the cap."""
    _earlier_alerts(store, same_minute=True)
    (result,) = _run(store, 10)
    assert result.state == record.ALERTED


def test_once_one_is_stopped_the_next_qualified_alert_is_sent_and_held_to_the_close(store):
    _earlier_alerts(store)
    (result,) = _run(store, 10, stopped=EARLIER[1])                     # its 09:19 bar went through the stop
    assert result.state == record.ALERTED and result.contract == "RELIANCE26NOV1520CE"
    (idea,) = store.ideas("ACTIVE", 10, None, False, 0, "full")
    assert idea["exit_state"].get(HOLD_TO_CLOSE) is True
    log = [r for r in _rows(store, "SELECT * FROM option_lane_log") if r["state"] == "ALERTED"
           and not r["trigger_id"].startswith("earlier")][0]
    time_exit = json.loads(log["levels_json"])["time_exit"]
    assert time_exit == {"rule": "hold to the session close (the F&O close)",
                         "at": shared.session.load().at(DAY, shared.session.load().close_time(DAY, "FO")).isoformat()}
    (inbox,) = _rows(store, "SELECT * FROM notification_inbox")
    assert "or the session close; holding longer is your own call." in inbox["message"]


def test_a_lane_idea_held_to_the_close_is_not_closed_at_the_plan_exit_but_at_the_f_and_o_close():
    params = load_params()
    entry_at = datetime(2026, 11, 6, 14, 0, tzinfo=IST)
    idea = open_idea(idea_id="lane-1", kind="OPTION", symbol="RELIANCE", side="BUY", family="INTRADAY_BREAKOUT",
                     horizon="OPTION", entry=25.0, entry_at=entry_at, stop=20.0, targets=[40.0, 45.0, 50.0],
                     reasons=[], opened_session=DAY)
    idea.exit_state[HOLD_TO_CLOSE] = True
    sched = shared.session.load()
    close = sched.at(DAY, sched.close_time(DAY, "FO"))                   # the F&O close, from the session owner
    plan = datetime.combine(DAY, plan_exit_time(params, DAY), IST)        # the default plan exit (15:15)
    assert close > plan
    events, at = [], datetime(2026, 11, 6, 15, 5, tzinfo=IST)
    while at < close:                                                    # 5-minute bars from 15:05 to the close
        events += step_option(idea, Bar(at, 26, 27, 25, 26 + at.minute / 100, 1), 5, params)
        at += timedelta(minutes=5)
        if at == plan:   # this bar ended at the plan exit: the default plan would close here
            assert idea.status == "ACTIVE" and events == []
    (flat,) = events
    last = close - timedelta(minutes=5)
    assert flat.type == "TIME_EXIT" and flat.detail["reason"] == PLAN_EXIT_REASON
    assert flat.at == close and flat.price == 26 + last.minute / 100   # the close of the last bar ending by the close
    assert plan_exit_today(idea.exit_state, DAY) is False                # no 15:15 countdown on its card


def test_the_replay_judge_and_the_scorecard_read_the_same_exit_plan():
    from backtest.sandbox.lane_outcome import lane_exit_variant
    assert lane_exit_variant() == "close" == check.exit_plan(load_params())
    p = load_params()
    assert lane_exit_variant({**p, "option_lane": {**p["option_lane"], "exit_plan": "plan"}}) == "plan"


def test_the_exit_line_says_the_session_close():
    assert exit_plan_line([40.0], 20.0, at_close=True) == \
        "Plan: exit at target ₹40 or stop ₹20, or the session close; holding longer is your own call."
