"""T-2644 (mandate W2): the market-data trace candles -> indicators -> signal -> idea levels on RECORDED data.

Fixture ``fixtures/abb_2026-11-04_trace.json``: ABB on Wed 4 Nov 2026 as Kite served it (1-minute and 5-minute bars,
260 daily bars before, the 20-session 5-minute volume profile) and the 1-minute bars of ABB26NOV6700CE, from the
5 Nov after-close volume copy. On that day the backtest's REAL_OPTION layer took an INTRADAY_BREAKOUT CE trade on
ABB26NOV6700CE at 10:00 (planned entry 236.85, stop 195.40, T1 278.30). Each step is checked against the step before
it with an independent computation written here (never the code under test):

1. candles: the 1-minute bars resampled to 5 minutes (the live ``ideas.bar_source.resample`` and the backtest's
   ``backtest.core.data.resample``) equal Kite's own 5-minute bars, OHLC and volume;
2. indicators: session VWAP, Wilder ATR and the SMA-seeded EMA on those bars equal a naive recomputation;
3. signal: the first 5-minute bar that closes above the opening range high, the prior-day high and VWAP on a 3x
   time-of-day volume surge is the 09:55 bar; it is confirmed at the bar CLOSE (10:00), never before; truncating the
   bars at any earlier close gives no signal and later bars never change it (no look-ahead, no repaint);
4. idea levels: the premium stop is the Black-Scholes price at the signal's invalidation at the entry's own implied
   volatility, floored at min_risk_pct below entry, and the targets are R multiples; they equal the backtest trade.
Fixed data, no clock: the session schedule supplies the open.
"""
import json
import math
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

import shared.session
from backtest.core.data import resample as backtest_resample
from ideas.bar_source import resample as live_resample
from ideas.candles import UTC, Candle
from ideas.ideas.equity import daily_contexts
from ideas.ideas.options import Contract, find_intraday_signal, premium_levels
from ideas.ideas.params import load_params
from ideas.ideas.rvol import SlotProfile
from ideas.ideas.series import IST, Bar, atr, session_vwap
from shared.contracts.indicators import ema
from shared.contracts.option_facts import bs_price, implied_vol

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "abb_2026-11-04_trace.json").read_text(encoding="utf-8"))
DAY = date.fromisoformat(FIXTURE["day"])
PARAMS = load_params()


def _ts(hhmm: str, day: date = DAY) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(day, time(h, m), IST)


def _bars(rows, day: date = DAY) -> list[Bar]:
    return [Bar(_ts(r[0], day), r[1], r[2], r[3], r[4], r[5]) for r in rows]


MINUTE = _bars(FIXTURE["minute"])
KITE_5M = _bars(FIXTURE["five_minute_kite"])
DAILY = [Bar(datetime.combine(date.fromisoformat(r[0]), time(9, 15), IST), *r[1:]) for r in FIXTURE["daily"]]
PROFILE = SlotProfile(FIXTURE["profile"]["slot_minutes"],
                      {time(*map(int, k.split(":"))): v for k, v in FIXTURE["profile"]["avg"].items()},
                      FIXTURE["profile"]["sessions"], FIXTURE["profile"]["min_sessions"])
OPTION = _bars(FIXTURE["option"]["minute"])
CONTRACT = Contract(FIXTURE["option"]["tradingsymbol"], 1, "ABB", date.fromisoformat(FIXTURE["option"]["expiry"]),
                    FIXTURE["option"]["strike"], "CE", FIXTURE["option"]["lot_size"])


def _ohlcv(b: Bar) -> tuple:
    return (b.ts, b.open, b.high, b.low, b.close, b.volume)


# ── 1. candles ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_recorded_minutes_are_one_continuous_session_on_the_kite_grid():
    open_at = shared.session.session_open_at(DAY)
    assert MINUTE[0].ts == open_at and [b.ts for b in MINUTE] == [open_at + timedelta(minutes=i) for i in range(360)]
    for b in MINUTE:                                     # every bar is internally consistent
        assert b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high and b.volume >= 0


def test_five_minute_candles_from_the_minutes_equal_kites_own_five_minute_candles():
    ours = backtest_resample(MINUTE, 5)
    assert [_ohlcv(b) for b in ours] == [_ohlcv(b) for b in KITE_5M]
    candles = [Candle(b.ts.astimezone(UTC), (b.ts + timedelta(minutes=1)).astimezone(UTC), b.open, b.high, b.low,
                      b.close, int(b.volume), True, "1m") for b in MINUTE]
    live = live_resample(candles, "5m", through=_ts("15:15"))
    assert [(c.open_time, c.open, c.high, c.low, c.close, c.volume) for c in live] == \
           [(b.ts.astimezone(UTC), b.open, b.high, b.low, b.close, b.volume) for b in KITE_5M]
    # a bucket that can still receive a minute is never returned (10:00 bucket at 10:03)
    early = live_resample(candles, "5m", through=_ts("10:03"))
    assert early[-1].open_time == _ts("09:55").astimezone(UTC)


# ── 2. indicators ───────────────────────────────────────────────────────────────────────────────────────────────

def test_session_vwap_atr_and_ema_equal_a_naive_recomputation_on_the_recorded_bars():
    bars = KITE_5M
    pv = vol = 0.0
    for b, got in zip(bars, session_vwap(bars)):
        pv += (b.high + b.low + b.close) / 3 * b.volume
        vol += b.volume
        assert got == pytest.approx(pv / vol, rel=1e-12)
    trs = [bars[0].high - bars[0].low] + [max(b.high - b.low, abs(b.high - p.close), abs(b.low - p.close))
                                          for p, b in zip(bars, bars[1:])]
    want = sum(trs[:14]) / 14
    got = atr(bars, 14)
    assert got[:13] == [None] * 13 and got[13] == pytest.approx(want)
    for tr, value in zip(trs[14:], got[14:]):
        want = (want * 13 + tr) / 14
        assert value == pytest.approx(want, rel=1e-12)
    closes = [b.close for b in DAILY]
    e9 = ema(closes, 9)
    cur = sum(closes[:9]) / 9
    for c, value in zip(closes[9:], e9[9:]):
        cur = 2 / 10 * c + (1 - 2 / 10) * cur
        assert value == pytest.approx(cur, rel=1e-12)


# ── 3. signal ───────────────────────────────────────────────────────────────────────────────────────────────────

def _signal(bars):
    return find_intraday_signal(daily_contexts("ABB", DAILY)[-1], bars, PARAMS, profile=PROFILE)


def test_the_signal_is_the_first_qualifying_bar_by_an_independent_check():
    prev = daily_contexts("ABB", DAILY)[-1]
    assert prev.session < DAY and prev.high == DAILY[-1].high          # the prior day, never the session's own
    opts = PARAMS["options"]
    range_end = shared.session.session_open_at(DAY) + timedelta(minutes=opts["opening_range_minutes"])
    or_high = max(b.high for b in KITE_5M if b.ts < range_end)
    vwaps = session_vwap(KITE_5M)
    first = None
    for b, v in zip(KITE_5M, vwaps):
        slot = b.ts.astimezone(IST).time()
        avg = PROFILE.avg.get(time(slot.hour, slot.minute // 5 * 5))
        if b.ts < range_end or not avg:
            continue
        if b.volume / avg >= opts["min_bar_volume_ratio"] and b.close > max(or_high, prev.high, v):
            first = b
            break
    sig = _signal(KITE_5M)
    assert first is not None and sig is not None and sig.side == "CE"
    assert sig.bar == first and sig.bar.ts == _ts("09:55")
    assert sig.spot == first.close and sig.opening_high == or_high
    assert sig.invalidation == round(min(prev.high, sig.vwap, or_high), 2)


def test_the_signal_is_confirmed_at_the_bar_close_and_never_repaints():
    sig = _signal(KITE_5M)
    assert sig.confirmed_at == sig.bar.ts + timedelta(minutes=5) == _ts("10:00")
    for k in range(1, len(KITE_5M) + 1):
        seen = _signal(KITE_5M[:k])                       # only the bars closed by KITE_5M[k-1]'s close
        closed_by = KITE_5M[k - 1].ts + timedelta(minutes=5)
        if closed_by < sig.confirmed_at:
            assert seen is None
        else:
            assert seen is not None and seen.bar == sig.bar and seen.invalidation == sig.invalidation


# ── 4. idea levels ─────────────────────────────────────────────────────────────────────────────────────────────

def test_the_idea_levels_follow_the_signal_and_equal_the_backtest_trade():
    sig = _signal(KITE_5M)
    at = sig.confirmed_at
    known = [b for b in OPTION if b.ts + timedelta(minutes=1) <= at]
    entry = known[-1].close                                # the last closed premium bar at the signal time
    levels = premium_levels(entry, sig.spot, sig.invalidation, CONTRACT, at, PARAMS)
    opts = PARAMS["options"]
    years = (shared.session.option_expiry_at(CONTRACT.expiry) - at).total_seconds() / (365 * 86400)
    iv = implied_vol(entry, sig.spot, CONTRACT.strike, years, opts["risk_free_rate"], "CE")
    mapped = bs_price(sig.invalidation, CONTRACT.strike, years, iv, opts["risk_free_rate"], "CE")
    stop = math.floor(round(min(mapped, entry * (1 - opts["min_risk_pct"] / 100)) / 0.05, 6)) * 0.05
    assert levels.stop == pytest.approx(stop, abs=1e-9) and levels.stop < entry
    risk = entry - levels.stop
    assert levels.targets == pytest.approx(tuple(round(entry + k * risk, 2) for k in opts["targets_r"]), abs=0.051)
    assert levels.implied_vol == round(iv, 4)
    # the backtest's REAL_OPTION trade of the same signal (trades.jsonl of 5 Nov): the same plan
    assert (entry, levels.stop, levels.targets[0]) == (236.85, 195.4, 278.3)
