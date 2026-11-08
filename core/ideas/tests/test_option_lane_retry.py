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
from ideas.ideas.options import Contract
from ideas.ideas.params import load_params
from ideas.ideas.series import Bar
from ideas.ideas.store import IdeaStore

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
CHAIN = [Contract(f"RELIANCE26NOV{k}CE", 1000 + k, "RELIANCE", date(2026, 11, 24), float(k), "CE", 500, 0.05, "NFO")
         for k in range(1460, 1560, 20)]
BODY = {"target_session": DAY.isoformat(), "picks": [
    {"symbol": "RELIANCE", "daily_key": "RELIANCE", "types": [
        {"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 1500.0}]}]}
STRATEGY = my_strategies.Strategy(
    id="trend", name="Running trend", family="MY_TREND", enabled=True, direction=1, universe="all", evidence="none",
    backtest={}, config={"hold": {"horizon": "same_day"}, "timeframe_minutes": 1}, grade="SMALL EDGE",
    grade_line="a record")
MINE = my_strategies.Settings(enabled=True, line="My strategy", strategies=(STRATEGY,))


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _quote(contract, now, age_s):
    return ({"source": "KITE_WS_LIVE", "timestamp": (now - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": 24.9, "askPrice": 25.2, "openInterest": 60000}}, None)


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
    return LaneDeps(params=load_params(), tokens={"RELIANCE": 7}, contracts={"RELIANCE": CHAIN}, index_tokens={},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: BODY if rows else None,
                    prev_levels=lambda day, roots: {}, signals=mine, clock=lambda: now,
                    monotonic=lambda: next(ticks) * 0.01, recorder=record.StoreRecorder(store), pending=PENDING,
                    mine=MINE if signals else my_strategies.Settings())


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


def test_a_retried_trigger_keeps_its_own_candle_and_a_newer_candle_is_a_new_trigger(store):
    ages = iter([40.0, 1.0])
    (first,) = asyncio.run(runner.run_bar_close(_at("10:00"), _deps(store, _at("10:00"), ages, rows=False,
                                                                     signals=[_signal("09:59")])))
    assert first.state == "RETRY" and first.bar_close_at.strftime("%H:%M") == "10:00"
    results = asyncio.run(runner.run_bar_close(_at("10:01"), _deps(store, _at("10:01"), ages, rows=False,
                                                                     signals=[_signal("10:00")])))
    by_close = {r.bar_close_at.strftime("%H:%M"): r for r in results}
    assert set(by_close) == {"10:00", "10:01"}
    assert by_close["10:00"].state == "ALERTED" and by_close["10:00"].delay_s == 65.0   # from its own 10:00 close
    assert by_close["10:01"].state == "ALERTED" and by_close["10:01"].delay_s == 5.0


def test_a_price_read_is_retried_for_at_most_two_closes_then_not_alerted_without_a_sound(store):
    ages = itertools.repeat(40.0)   # every read is too old
    states = [[r.state for r in asyncio.run(runner.run_bar_close(_at(t), _deps(store, _at(t), ages)))]
              for t in ("09:25", "09:26", "09:27", "09:28")]
    assert states == [["RETRY"], ["RETRY"], ["REFUSED"], []]   # the 09:25 candle: 0, 1, then 2 closes old: ended
    with store.connect() as conn:
        last = dict(conn.execute("SELECT * FROM option_lane_log ORDER BY id DESC LIMIT 1").fetchone())
        desk = [dict(r) for r in conn.execute("SELECT status, title FROM notification_inbox")]
        severities = [r[0] for r in conn.execute("SELECT severity FROM alerts")]
    assert last["words"] == "Not alerted: price could not be read for 2 min" and last["failed_check"] == "price"
    assert len(desk) == 1 and desk[0]["status"] == "ALERT_ONLY"
    assert desk[0]["title"].endswith("Not alerted: price could not be read for 2 min")
    assert all(s == "info" for s in severities)


def test_the_retry_limit_reads_the_config():
    cfg = check.settings(load_params())
    assert cfg["max_retry_closes"] == 2
    close = OPENED + timedelta(minutes=10)
    failed = check.Verdict(False, check.PRICE, False, "Price could not be read: no bid and ask", {})
    assert check.retry_over(failed, close, close + timedelta(minutes=1, seconds=59), cfg) is failed
    ended = check.retry_over(failed, close, close + timedelta(minutes=2, seconds=2), cfg)
    assert ended.final and ended.words == "Not alerted: price could not be read for 2 min"
    spread = check.Verdict(False, check.SPREAD, True, "Not alerted: spread 2% (max 1.5%)", {})
    assert check.retry_over(spread, close, close + timedelta(hours=1), cfg) is spread


def test_minutes_left_are_floored_and_the_shown_number_is_the_compared_one():
    now = OPENED + timedelta(hours=1)
    cfg = {"quote_max_age_s": 15, "max_half_spread_pct": 1.5, "min_oi_lots": 100, "min_minutes_left": 15}
    contract = {"tradingsymbol": "RELIANCE26NOV1520CE", "lot_size": 500}
    answer = _quote(contract, now, 1.0)
    short = check.judge(answer, contract, now, now + timedelta(minutes=14, seconds=36), cfg)
    assert short.failed == check.TIME and short.words == "Not alerted: 14 min left (min 15)"
    assert short.facts["minutes_left"] == 14
    assert check.judge(answer, contract, now, now + timedelta(minutes=15), cfg).passed
    assert check.judge(answer, contract, now, now + timedelta(minutes=15, seconds=59), cfg).facts["minutes_left"] == 15
