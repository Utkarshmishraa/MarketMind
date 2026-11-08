"""T-2988: golden bars of every former 1m -> N-minute resampler of the ideas service (and the shared EMA-pullback
read), fixed before the copies became calls of the one resampler (shared.contracts.engine_bars.resample). Each test
states its copy's anchor and edge rules; they passed on the old code and must pass unchanged on the new.

Fixture: minute k after the first bar opens 100+k, high +2, low -1, close +0.5, volume 10(k+1); one minute missing.
Real session_schedule.yaml (NORMAL 09:15, MUHURAT 14:20, a pending day pinned in memory); no clock, no network."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas import bar_source
from ideas.candles import IST, UTC, Candle
from ideas.ideas import confirmation, market_now, paper_trials, staged
from ideas.ideas.series import Bar
from shared.contracts import ema_pullback
from shared.contracts.engine_bars import MinuteRow

NORMAL = date(2026, 11, 4)
MUHURAT = date(2026, 11, 8)
PENDING = date(2026, 11, 7)
ONE = timedelta(minutes=1)


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def offsets(n: int, missing: tuple[int, ...] = ()) -> list[int]:
    return [k for k in range(n) if k not in missing]


def ist_bars(start: datetime, ks: list[int], utc: bool = False) -> list[Bar]:
    return [Bar((start + k * ONE).astimezone(UTC) if utc else start + k * ONE, 100.0 + k, 102.0 + k, 99.0 + k,
                100.5 + k, 10.0 * (k + 1)) for k in ks]


def candles(start: datetime, ks: list[int]) -> list[Candle]:
    return [Candle((start + k * ONE).astimezone(UTC), (start + (k + 1) * ONE).astimezone(UTC), 100.0 + k, 102.0 + k,
                   99.0 + k, 100.5 + k, 10 * (k + 1), True, "1m") for k in ks]


def rows(start: datetime, ks: list[int]) -> list[MinuteRow]:
    return [MinuteRow((start + k * ONE).astimezone(UTC), 100.0 + k, 102.0 + k, 99.0 + k, 100.5 + k, 10 * (k + 1))
            for k in ks]


def hm(t: datetime) -> str:
    return t.astimezone(IST).strftime("%H:%M")


NORMAL_5M = [("09:15", 100.0, 106.0, 99.0, 104.5, 150), ("09:20", 105.0, 111.0, 104.0, 109.5, 320),
             ("09:25", 110.0, 116.0, 109.0, 114.5, 650)]          # 09:22 missing: 09:20 is built from the four that traded


@pytest.fixture
def pending_day():
    sched = shared.session.load()
    shared.session.pin(replace(sched, pending_special=frozenset({PENDING.isoformat()})))
    yield
    shared.session.unpin()


# ---- ideas.bar_source.resample: anchor = the day's known open (pending / uncovered day: no bucket, logged); a bucket is
# returned once its end <= through; missing minutes allowed (Kite builds from the minutes that traded); open time UTC
def test_bar_source_resample_known_open_partial_buckets_and_utc_stamps():
    out = bar_source.resample(candles(at(NORMAL, 9, 15), offsets(17, (7,))), "5m", at(NORMAL, 9, 32))
    assert [(hm(c.open_time), c.open, c.high, c.low, c.close, c.volume) for c in out] == NORMAL_5M
    assert all(c.open_time.tzinfo == UTC and c.close_time - c.open_time == 5 * ONE and c.interval == "5m" for c in out)
    assert bar_source.resample(candles(at(NORMAL, 9, 15), offsets(17)), "5m", at(NORMAL, 9, 35))[-1].open_time \
        == at(NORMAL, 9, 30).astimezone(UTC)                     # through == the bucket's end: closed


def test_bar_source_resample_muhurat_from_its_open_and_pending_day_has_none(pending_day):
    out = bar_source.resample(candles(at(MUHURAT, 14, 20), offsets(30)), "15m", at(MUHURAT, 14, 50))
    assert [(hm(c.open_time), c.open, c.close, c.volume) for c in out] == [("14:20", 100.0, 114.5, 1200),
                                                                         ("14:35", 115.0, 129.5, 3450)]
    assert bar_source.resample(candles(at(PENDING, 10, 0), offsets(30)), "15m", at(PENDING, 11, 0)) == []
    assert bar_source.resample(candles(at(NORMAL, 9, 15), offsets(3)), "1m", at(NORMAL, 9, 17)) \
        == candles(at(NORMAL, 9, 15), offsets(2))                # 1m: the closed minutes themselves


def test_bar_source_bucket_open_contract(pending_day):
    assert bar_source.bucket_open(at(MUHURAT, 14, 34), 15) == at(MUHURAT, 14, 20).astimezone(UTC)
    assert bar_source.bucket_open(at(MUHURAT, 14, 34), 15).tzinfo == UTC
    with pytest.raises(bar_source.UnknownSessionGrid):
        bar_source.bucket_open(at(PENDING, 11, 0), 15)


# ---- ideas.ideas.confirmation.bucket_bars: anchor = the known open; minutes after ``at`` left out; a bucket returned
# once start + step <= at; missing minutes allowed; stamps in IST
def test_confirmation_bucket_bars(pending_day):
    out = confirmation.bucket_bars(ist_bars(at(NORMAL, 9, 15), offsets(17, (7,)), utc=True), at(NORMAL, 9, 32), 5)
    assert [(hm(b.ts), b.open, b.high, b.low, b.close, b.volume) for b in out] == NORMAL_5M
    assert all(b.ts.tzinfo == IST for b in out)
    muh = confirmation.bucket_bars(ist_bars(at(MUHURAT, 14, 20), offsets(30)), at(MUHURAT, 14, 50), 15)
    assert [hm(b.ts) for b in muh] == ["14:20", "14:35"]
    assert confirmation.bucket_bars(ist_bars(at(PENDING, 10, 0), offsets(30)), at(PENDING, 11, 0), 5) == []


# ---- ideas.ideas.paper_trials.five_minute: anchor = the clock (minute // 5); a minute counts once closed by ``now``;
# a slot once its end <= now; missing minutes allowed; stamps keep the bars' own time zone
def test_paper_trials_five_minute_clock_grid():
    out = paper_trials.five_minute(ist_bars(at(NORMAL, 9, 15), offsets(17, (7,))), at(NORMAL, 9, 32))
    assert [(hm(b.ts), b.open, b.high, b.low, b.close, b.volume) for b in out] == NORMAL_5M
    utc = paper_trials.five_minute(ist_bars(at(NORMAL, 9, 15), offsets(10), utc=True), at(NORMAL, 9, 25))
    assert [b.ts.tzinfo for b in utc] == [UTC, UTC]
    muh = paper_trials.five_minute(ist_bars(at(MUHURAT, 14, 22), offsets(6)), at(MUHURAT, 14, 30))
    assert [(hm(b.ts), b.open, b.close) for b in muh] == [("14:20", 100.0, 102.5),("14:25", 103.0, 105.5)]


# ---- paper_trials.resample: anchor = the day's first 5-minute bar; a bucket needs n consecutive bars (by position);
# the bar carries no volume; the index of its last 5-minute bar
def test_paper_trials_resample_from_the_first_bar():
    day = [Bar(at(NORMAL, 9, 20) + 5 * i * ONE, 100.0 + i, 102.0 + i, 99.0 + i, 100.5 + i, 7.0) for i in range(7) if i != 4]
    out = paper_trials.resample(day, 3)
    assert [(i, hm(b.ts), b.open, b.high, b.low, b.close, b.volume) for i, b in out] == [
        (2, "09:20", 100.0, 104.0, 99.0, 102.5, 0)]           # 09:35-09:45 lacks 09:40: no bar; 09:50 alone: no bar


# ---- ideas.ideas.staged: clock 5-minute grid on IST
def test_staged_five_minute_highs_need_all_five_minutes():
    bars = ist_bars(at(NORMAL, 9, 15), offsets(17, (7,)), utc=True)
    out = staged._five_minute_highs(bars + bars[:2])                           # duplicates collapse
    assert [(hm(t), h, l) for t, h, l in out] == [("09:20", 106.0, 99.0), ("09:30", 116.0, 109.0)]
    assert all(t.tzinfo == IST for t, _, _ in out)


def test_staged_five_minute_ohlc_counts_five_bars_closed_by_at():
    out = staged._five_minute_ohlc(ist_bars(at(NORMAL, 9, 15), offsets(17, (7,)), utc=True), at(NORMAL, 9, 35))
    assert [(hm(t), h, l, c) for t, h, l, c in out] == [("09:20", 106.0, 99.0, 104.5), ("09:30", 116.0, 109.0, 114.5)]


# ---- ideas.ideas.market_now._buckets: anchor = the first closed bar; high / low only; the last bucket only when its
# end <= the last bar's close
def test_market_now_buckets_from_the_first_bar():
    out = market_now._buckets(ist_bars(at(NORMAL, 9, 17), offsets(12, (4,))), 5)
    assert [(hm(b["start"]), hm(b["end"]), b["high"], b["low"]) for b in out] == [
        ("09:17", "09:22", 105.0, 99.0), ("09:22", "09:27", 111.0, 104.0)]


# ---- shared.contracts.ema_pullback.closed_candles: anchor = shared.session.grid_open (the session grid); a candle once
# its end <= through; missing minutes allowed; float volume; stamps IST
def test_ema_pullback_closed_candles():
    out = ema_pullback.closed_candles(rows(at(NORMAL, 9, 15), offsets(17, (7,)))[::-1], 5, at(NORMAL, 9, 32))
    assert [(hm(c.at), c.open, c.high, c.low, c.close, c.volume) for c in out] == NORMAL_5M
    assert all(c.at.tzinfo == IST and isinstance(c.volume, float) for c in out)
    muh = ema_pullback.closed_candles(rows(at(MUHURAT, 14, 20), offsets(30)), 15, at(MUHURAT, 14, 50))
    assert [hm(c.at) for c in muh] == ["14:20", "14:35"]
