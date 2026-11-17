"""Review A F-2 (P0, 17 Nov 2026; live 16 Nov: BANKEX CE My strategy 09:45, NIFTYNXT50 PE My strategy 10:30 and 14:15
ended "price could not be read", no alert on either all day): a signal that hits OUR OWN read failure (a quote, the
underlying's or NIFTY's bars, seen late) is its own reason in plain words ("could not read the quote", "could not read
the underlying's bars") and is tried again on a later close for every source (My strategies too, the T-3692 pattern of
fire.RETRIED_AFTER), never recorded as a rule refusal ("qualification", "regime"). Fixed instants, mocked bars and
quotes; every price is SIMULATED. Each test fails on the code before the fix."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import shared.session
from ideas.ideas.option_lane import check, fire, qualify, qualify_read, record
from shared.contracts.ideas_params import load_params

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
WINDOWS = {"MY_TREND": (OPENED, OPENED + timedelta(hours=6))}
GRADES = {"MY_TREND": "Small edge"}


def _signal(candle_open: datetime) -> dict:
    return {"signal_id": "one-cross", "session": DAY.isoformat(), "family": "MY_TREND", "symbol": "BANKEX",
            "side": "CE", "trigger_bar": {"tf": "15m", "ts_open": candle_open.isoformat()}, "trigger_close": 1505.0,
            "invalidation": 1490.0}


def test_a_my_strategy_signal_our_read_failed_is_tried_again_on_a_later_candle():
    first_candle, later_candle = OPENED + timedelta(minutes=15), OPENED + timedelta(minutes=30)
    (first,) = fire.strategy_triggers([_signal(first_candle)], GRADES, WINDOWS)
    at = later_candle + timedelta(minutes=15, seconds=2)
    for ours in ("price", record.MISSED, check.DATA, record.NOT_SENT):
        got = fire.strategy_triggers([_signal(later_candle)], GRADES, WINDOWS, {first.trigger_id: ours}, at, 2)
        assert len(got) == 1, f"old code: {ours} ended the My strategy signal for the day"
        (retry,) = got
        assert retry.trigger_id != first.trigger_id and retry.bar_close_at == at.replace(second=0)
        # the retry's own quality refusal or alert ends the chain; a second read failure tries once more
        assert fire.strategy_triggers([_signal(later_candle)], GRADES, WINDOWS,
                                      {first.trigger_id: ours, retry.trigger_id: "spread"}, at, 2) == []
        (third,) = fire.strategy_triggers([_signal(later_candle)], GRADES, WINDOWS,
                                          {first.trigger_id: ours, retry.trigger_id: "price"}, at, 2)
        assert third.trigger_id not in (first.trigger_id, retry.trigger_id)
    # its own rule's refusals stay final, as before; an alert too
    for final in ("qualification", "regime", "spread", "oi", record.ALERTED, record.NO_CONTRACT):
        assert fire.strategy_triggers([_signal(later_candle)], GRADES, WINDOWS, {first.trigger_id: final}, at, 2) == []
    # never a late alert: a candle more than max_retry_closes old gives no retry
    stale = at + timedelta(minutes=3)
    assert fire.strategy_triggers([_signal(later_candle)], GRADES, WINDOWS, {first.trigger_id: "price"}, stale, 2) == []


def test_a_level_refused_for_a_bars_read_is_tried_again():
    assert check.DATA in fire.RETRIED_AFTER and check.DATA in record.LOG_ONLY_CHECKS


def _deps(fail: set):
    """index BANKEX + NIFTY; ``fail``: the (token, interval) reads that raise (a read not answered in time)."""
    async def bars(token, interval, since):
        if (token, interval) in fail:
            raise TimeoutError("bars arrived late")
        return []
    return SimpleNamespace(index_tokens={"NIFTY": 256265, "BANKEX": 12311}, tokens={}, schedule=None, bars=bars,
                           first_bar=None)


def _trigger():
    return fire.Trigger("t-bankex", "BANKEX", "CE", "MY_TREND", fire.MY_STRATEGY, None, OPENED + timedelta(minutes=30),
                        1505.0, 1490.0, "Small edge")


def test_the_underlyings_bars_not_read_is_a_read_failure_never_did_not_qualify():
    qcfg = qualify.settings({"option_lane": {"qualification": {**load_params()["option_lane"]["qualification"],
                                                               "by_regime": None}}})
    got = asyncio.run(qualify_read.qualify_triggers(_deps({(12311, "15m")}), [_trigger()], DAY, qcfg))["t-bankex"]
    assert not got.passed and got.failed == check.DATA, f"old code: {got.failed}"
    assert got.words == "Not alerted yet: could not read the underlying's bars; tried again on a later close"


def test_niftys_bars_not_read_is_a_read_failure_never_an_unknown_regime():
    qcfg = qualify.settings(load_params())
    got = asyncio.run(qualify_read.qualify_triggers(_deps({(256265, "5m")}), [_trigger()], DAY, qcfg))["t-bankex"]
    assert not got.passed and got.failed == check.DATA, f"old code: {got.failed}"
    assert "could not read NIFTY's 5-minute bars" in got.words


def _quote(**leg):
    now = OPENED + timedelta(minutes=30, seconds=5)
    return now, ({"source": "KITE_WS_LIVE", "timestamp": (now - timedelta(seconds=1)).isoformat(),
                  "leg": {"bidprice": 24.9, "askPrice": 25.2, "bidQty": 100000, "askQty": 100000, **leg}}, None)


def test_a_quote_with_no_open_interest_or_volume_is_a_read_to_retry_never_a_final_refusal():
    cfg = check.settings(load_params())
    contract = {"tradingsymbol": "BANKEX26NOV60000CE", "lot_size": 30, "tick_size": 0.05}
    close = OPENED + timedelta(hours=6)
    now, no_oi = _quote(totalTradedVolume=60000)
    v = check.judge(no_oi, contract, now, close, cfg)
    assert v.failed == check.PRICE and not v.final, f"old code: final {v.failed}"
    assert v.words == "Could not read the quote: it had no open interest"
    now, no_volume = _quote(openInterest=150000)
    v = check.judge(no_volume, contract, now, close, cfg)
    assert v.failed == check.PRICE and not v.final, f"old code: final {v.failed}"
    ended = check.retry_over(v, OPENED + timedelta(minutes=30), now + timedelta(minutes=2), cfg)
    assert ended.final and ended.words == ("Not alerted yet: could not read the quote for 2 min; tried again on a later close "
                                           "(it had no traded volume)")   # T-4006: with its reason
