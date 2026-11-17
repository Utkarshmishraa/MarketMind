"""T-3266 round 2 (replays of 5-6 Nov): a retried trigger keeps its own candle, a price read is retried only while the
candle is at most option_lane.max_retry_closes one-minute closes old, and the minutes left are floored with the same
number shown. Fixed instants, mocked bars and quotes; every price is SIMULATED. Each test fails on the code before this
change (the newer candle replaced the retried one; retries ran all day; 14.6 minutes read "15 min left (min 15)")."""
from __future__ import annotations

import asyncio
import itertools
from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import check, record, runner
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only


def _four_checks(params: dict) -> dict:
    """These tests judge the four trading checks alone: the T-3291 qualification step is switched off here (its own
    tests: test_t3291_lane_qualification.py)."""
    return {**params, "option_lane": {**params["option_lane"], "qualification": {"enabled": False}}}


DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
CHAIN = [Contract(f"RELIANCE26NOV{k}CE", 1000 + k, "RELIANCE", date(2026, 11, 24), float(k), "CE", 500, 0.05, "NFO")
         for k in range(1460, 1560, 20)]
BODY = {"target_session": DAY.isoformat(), "picks": [
    {"symbol": "RELIANCE", "daily_key": "RELIANCE", "types": [
        {"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 1500.0}]}]}
STRATEGY = my_strategies.Strategy(
    id="trend", name="Running trend", family="MY_TREND", enabled=True, direction=1, universe="all", evidence="none",
    backtest={}, config={"hold": {"horizon": "same_day"}, "timeframe_minutes": 1})
MINE = my_strategies.Settings(enabled=True, line="My strategy", strategies=(STRATEGY,))
GRADES = {"MY_TREND": {"grade": "SMALL EDGE", "word": "Small edge", "line": "a record"}}   # T-3588: the library's grade


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _quote(contract, now, age_s):
    return ({"source": "KITE_WS_LIVE", "timestamp": (now - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": 24.9, "askPrice": 25.2, "openInterest": 150000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)


def _deps(store, at, ages, *, rows=True, signals=(), lag_s=3.0) -> LaneDeps:
    ticks = itertools.count()
    now = at + timedelta(seconds=lag_s)

    async def bars(token, interval, since):
        closes = [1495.0] * 5 + [1505.0] * 60
        return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 1000)
                for i, c in enumerate(closes[:int((at - OPENED).total_seconds() // 60)])]

    async def quotes(contracts):
        age = next(ages)
        return {c["tradingsymbol"]: _quote(c, now, age) for c in contracts}

    async def mine(_at):
        return list(signals)
    return LaneDeps(params=baseline_only(_four_checks(load_params())), tokens={"RELIANCE": 7}, contracts={"RELIANCE": CHAIN}, index_tokens={},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: BODY if rows else None,
                    prev_levels=lambda day, roots: {}, signals=mine, clock=lambda: now,
                    monotonic=lambda: next(ticks) * 0.01, recorder=record.StoreRecorder(store), pending=PENDING,
                    mine=MINE if signals else my_strategies.Settings(), grades=GRADES)


PENDING: dict = {}


@pytest.fixture(autouse=True)
def fresh_pending():
    PENDING.clear()
    yield
    PENDING.clear()


def _at(hhmm: str) -> datetime:
    return datetime.combine(DAY, datetime.strptime(hhmm, "%H:%M").time(), OPENED.tzinfo) + timedelta(seconds=2)


def _signal(candle_open: str) -> dict:
    """my_strategies.scan's signal: the same signal id (one cross) on every later candle of a running trend."""
    opened = datetime.combine(DAY, datetime.strptime(candle_open, "%H:%M").time(), OPENED.tzinfo)
    return {"signal_id": "one-cross", "session": DAY.isoformat(), "family": "MY_TREND", "symbol": "RELIANCE",
            "side": "CE", "trigger_bar": {"tf": "1m", "ts_open": opened.isoformat()}, "trigger_close": 1505.0,
            "invalidation": 1490.0}


def test_a_retried_trigger_keeps_its_first_candle_and_the_same_signal_later_adds_nothing(store):
    ages = iter([40.0, 1.0])
    (first,) = asyncio.run(runner.run_bar_close(_at("10:00"), _deps(store, _at("10:00"), ages, rows=False,
                                                                     signals=[_signal("09:59")])))
    assert first.state == "RETRY" and first.bar_close_at.strftime("%H:%M") == "10:00"
    (again,) = asyncio.run(runner.run_bar_close(_at("10:01"), _deps(store, _at("10:01"), ages, rows=False,
                                                                     signals=[_signal("10:00")])))
    assert again.state == "ALERTED" and again.bar_close_at.strftime("%H:%M") == "10:00"
    assert again.delay_s == 65.0   # from its own first candle, never the later one


def test_a_restart_between_two_closes_keeps_the_first_candle(store):
    """The 10:00 candle's price read fails; the service restarts (no memory of the retry); at 10:01 the same signal
    comes on the 10:00-10:01 candle: it is the stored 10:00 trigger, alerted with its delay from 10:00."""
    ages = iter([40.0, 1.0])
    (first,) = asyncio.run(runner.run_bar_close(_at("10:00"), _deps(store, _at("10:00"), ages, rows=False,
                                                                     signals=[_signal("09:59")])))
    assert first.state == "RETRY"
    PENDING.clear()   # the restart: a fresh service holds no pending trigger
    (again,) = asyncio.run(runner.run_bar_close(_at("10:01"), _deps(store, _at("10:01"), ages, rows=False,
                                                                     signals=[_signal("10:00")])))
    assert again.state == "ALERTED" and again.bar_close_at.strftime("%H:%M") == "10:00" and again.delay_s == 65.0
    with store.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT state FROM option_lane_log ORDER BY id")] == ["RETRY", "ALERTED"]


def test_after_a_restart_the_retry_limit_counts_from_the_first_candle(store):
    """Restarted at 10:03: the 10:00 trigger is 3 closes old, past its 2-close limit: it ends without a read."""
    reads = []
    (first,) = asyncio.run(runner.run_bar_close(_at("10:00"), _deps(store, _at("10:00"), iter([40.0]), rows=False,
                                                                     signals=[_signal("09:59")])))
    assert first.state == "RETRY"
    PENDING.clear()
    deps = _deps(store, _at("10:03"), itertools.repeat(1.0), rows=False, signals=[_signal("10:02")])

    async def count(contracts):
        reads.append(contracts)
        return {}
    deps.quote_reader = count
    (ended,) = asyncio.run(runner.run_bar_close(_at("10:03"), deps))
    assert ended.state == "REFUSED" and ended.bar_close_at.strftime("%H:%M") == "10:00" and reads == []
    assert ended.check == {"passed": False, "failed_check": "price",
                           "words": "Not alerted yet: could not read the quote for 2 min; tried again on a later close"}
    # review A F-2 (P0): our own read failed, so the same signal on a later, fresh candle is tried again (old code: [])
    (retry,) = asyncio.run(runner.run_bar_close(_at("10:04"), _deps(store, _at("10:04"), itertools.repeat(1.0),
                                                                     rows=False, signals=[_signal("10:03")])))
    assert retry.state == "ALERTED" and retry.bar_close_at.strftime("%H:%M") == "10:04" and retry.delay_s == 5.0


def test_one_alert_per_signal_over_a_five_candle_running_trend(store):
    """scan repeats one signal id on every later candle of a running trend (5 Nov NIFTY: 10:00, 10:45, 11:30 ...)."""
    results = []
    for close in ("10:00", "10:01", "10:02", "10:03", "10:04"):
        candle = (datetime.strptime(close, "%H:%M") - timedelta(minutes=1)).strftime("%H:%M")
        results += asyncio.run(runner.run_bar_close(_at(close), _deps(store, _at(close), itertools.repeat(1.0),
                                                                        rows=False, signals=[_signal(candle)])))
    assert [(r.state, r.bar_close_at.strftime("%H:%M")) for r in results] == [("ALERTED", "10:00")]
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM option_lane_log").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0] == 1


def test_an_underlying_with_no_listed_contract_gives_no_trigger(store):
    """23 and 26 Oct: BAJAJHLDNG had no option listed that day; its My strategy signal is never a decision."""
    signal = {**_signal("09:59"), "symbol": "BAJAJHLDNG"}
    deps = _deps(store, _at("10:00"), itertools.repeat(1.0), rows=False, signals=[signal])
    deps.contracts = {"RELIANCE": CHAIN,
                      "BAJAJHLDNG": [Contract("BAJAJHLDNG26OCT12000CE", 5, "BAJAJHLDNG", date(2026, 10, 27), 12000.0,
                                              "CE", 50, 0.05, "NFO")]}   # only an expired contract: none listed today
    assert asyncio.run(runner.run_bar_close(_at("10:00"), deps)) == []
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM option_lane_log").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM notification_inbox").fetchone()[0] == 0


def test_a_price_read_is_retried_for_at_most_two_closes_then_not_alerted_without_a_sound(store):
    ages = itertools.repeat(40.0)   # every read is too old
    states = [[r.state for r in asyncio.run(runner.run_bar_close(_at(t), _deps(store, _at(t), ages)))]
              for t in ("09:25", "09:26", "09:27", "09:28")]
    assert states == [["RETRY"], ["RETRY"], ["REFUSED"], []]   # the 09:25 candle: 0, 1, then 2 closes old: ended
    with store.connect() as conn:
        last = dict(conn.execute("SELECT * FROM option_lane_log ORDER BY id DESC LIMIT 1").fetchone())
        desk = [dict(r) for r in conn.execute("SELECT status, title FROM notification_inbox")]
        severities = [r[0] for r in conn.execute("SELECT severity FROM alerts")]
    # T-4006: the row says why (every read 40 s old): the contract's quote did not change since 09:26:20
    ended = "Not alerted yet: could not read the quote for 2 min; tried again on a later close (its quote did not change"
    assert last["words"].startswith(ended) and last["words"].endswith("too thin a contract)") and last["failed_check"] == "price"
    assert len(desk) == 1 and desk[0]["status"] == "ALERT_ONLY"
    assert ended in desk[0]["title"] and desk[0]["title"].endswith("too thin a contract)")
    assert all(s == "info" for s in severities)


def test_a_trigger_first_seen_late_is_missed_shown_once_and_never_a_late_alert(store):
    """A restart mid-session: the lane first sees the 09:25 candle at 09:28 (3 closes old, limit 2)."""
    from ideas.ideas import desk_action
    reads = []

    async def count(contracts):
        reads.append(contracts)
        return {}
    deps = _deps(store, _at("09:28"), itertools.repeat(1.0))
    deps.quote_reader = count
    (missed,) = asyncio.run(runner.run_bar_close(_at("09:28"), deps))
    assert missed.state == "MISSED" and missed.check["words"] == "Missed: seen 3 min after the 09:25 candle"
    assert missed.bar_close_at.strftime("%H:%M") == "09:25" and reads == []   # no quote read, no alert
    with store.connect() as conn:
        desk = [dict(r) for r in conn.execute("SELECT status, title, payload_json FROM notification_inbox")]
        severities = [r[0] for r in conn.execute("SELECT severity FROM alerts")]
        ideas = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
    assert len(desk) == 1 and desk[0]["status"] == "ALERT_ONLY" and ideas == 0
    assert desk[0]["title"].endswith("Missed: seen 3 min after the 09:25 candle")
    assert all(s == "info" for s in severities)
    item = store.inbox.select(statuses=["ALERT_ONLY"], categories=["OPTION_IDEA"])[0]
    out, group = desk_action.lane_verdict(item, item["payload"]["option_lane"], item["status"], now=_at("09:29"))
    assert out == {"desk_action": desk_action.WATCH, "watch_reason": "Missed: seen 3 min after the 09:25 candle"}
    assert group == "missed"
    assert asyncio.run(runner.run_bar_close(_at("09:29"), _deps(store, _at("09:29"), itertools.repeat(1.0)))) == []


def test_a_trigger_first_seen_at_the_limit_still_alerts(store):
    (result,) = asyncio.run(runner.run_bar_close(_at("09:27"), _deps(store, _at("09:27"), itertools.repeat(1.0))))
    assert result.state == "ALERTED" and result.delay_s == 125.0   # 2 closes old: inside the limit


def test_the_retry_limit_reads_the_config():
    cfg = check.settings(load_params())
    assert cfg["max_retry_closes"] == 2
    close = OPENED + timedelta(minutes=10)
    failed = check.Verdict(False, check.PRICE, False, "Price could not be read: no bid and ask", {})
    assert check.retry_over(failed, close, close + timedelta(minutes=1, seconds=59), cfg) is failed
    ended = check.retry_over(failed, close, close + timedelta(minutes=2, seconds=2), cfg)
    assert ended.final and ended.words == ("Not alerted yet: could not read the quote for 2 min; tried again on a later close "
                                           "(no bid and ask)")   # T-4006: with its reason
    spread = check.Verdict(False, check.SPREAD, True, "Not alerted: spread 2% (max 1.5%)", {})
    assert check.retry_over(spread, close, close + timedelta(hours=1), cfg) is spread


def test_minutes_left_are_floored_and_the_shown_number_is_the_compared_one():
    now = OPENED + timedelta(hours=1)
    cfg = {"quote_max_age_s": 15, "max_half_spread_pct": 1.5, "min_oi_lots": 100, "min_minutes_left": 15, "order_lots": 1,
           "min_volume_lots": 100}
    contract = {"tradingsymbol": "RELIANCE26NOV1520CE", "lot_size": 500}
    answer = _quote(contract, now, 1.0)
    short = check.judge(answer, contract, now, now + timedelta(minutes=14, seconds=36), cfg)
    assert short.failed == check.TIME and short.words == "Not alerted: 14 min left (min 15)"
    assert short.facts["minutes_left"] == 14
    assert check.judge(answer, contract, now, now + timedelta(minutes=15), cfg).passed
    assert check.judge(answer, contract, now, now + timedelta(minutes=15, seconds=59), cfg).facts["minutes_left"] == 15
