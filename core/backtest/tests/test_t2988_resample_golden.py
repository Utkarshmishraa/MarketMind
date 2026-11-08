"""T-2988: golden bars of the backtest's former 1m -> N-minute resamplers, fixed before they became calls of the one
resampler (shared.contracts.engine_bars.resample). Each test states its copy's anchor and edge rules; they passed on the
old code and must pass unchanged on the new.

Fixture: minute k after the first bar opens 100+k, high +2, low -1, close +0.5, volume 10(k+1); one minute missing.
Real session_schedule.yaml; no clock, no network."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from backtest import staged_replay
from backtest.core import data
from backtest.tools import strategy_matrix_study as sms
from backtest.tools import user_conditions_study as ucs
from ideas.ideas.series import IST, Bar

NORMAL = date(2026, 11, 4)
UNCOVERED = date(1990, 1, 2)          # no era of the session schedule covers it
ONE = timedelta(minutes=1)
UTC = __import__("datetime").timezone.utc


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def bars(start: datetime, ks: list[int], utc: bool = False) -> list[Bar]:
    return [Bar((start + k * ONE).astimezone(UTC) if utc else start + k * ONE, 100.0 + k, 102.0 + k, 99.0 + k,
                100.5 + k, 10.0 * (k + 1)) for k in ks]


def ks(n: int, missing: tuple[int, ...] = ()) -> list[int]:
    return [k for k in range(n) if k not in missing]


def hm(t: datetime) -> str:
    return t.astimezone(IST).strftime("%H:%M")


ALL_5M = [("09:15", 100.0, 106.0, 99.0, 104.5, 150.0), ("09:20", 105.0, 111.0, 104.0, 109.5, 320.0),
          ("09:25", 110.0, 116.0, 109.0, 114.5, 650.0), ("09:30", 115.0, 118.0, 114.0, 116.5, 330.0)]


# ---- backtest.core.data.resample: anchor = shared.session.fetch_start (the era's open; 00:00 IST on a date no era
# covers); EVERY bucket is returned, the forming last one too; missing minutes allowed; stamps IST
def test_backtest_data_resample_fetch_start_keeps_the_forming_bucket():
    out = data.resample(bars(at(NORMAL, 9, 15), ks(17, (7,)), utc=True), 5)
    assert [(hm(b.ts), b.open, b.high, b.low, b.close, b.volume) for b in out] == ALL_5M
    assert all(b.ts.tzinfo == IST for b in out)


def test_backtest_data_resample_on_a_date_no_era_covers_counts_from_midnight():
    out = data.resample(bars(at(UNCOVERED, 9, 15), ks(20)), 15)
    assert [hm(b.ts) for b in out] == ["09:15", "09:30"]          # 00:00 + k x 15: on the 09:15 grid by arithmetic
    out = data.resample(bars(at(UNCOVERED, 9, 20), ks(10)), 15)
    assert [hm(b.ts) for b in out] == ["09:15"]                    # 09:20 sits in the 09:15 clock bucket


# ---- backtest.staged_replay.five_minute_bars: anchor = the IST clock (minute // 5); every bucket, forming included;
# minutes sorted inside a bucket; stamps IST
def test_staged_replay_five_minute_bars_clock_grid_sorted_inside():
    out = staged_replay.five_minute_bars(bars(at(NORMAL, 9, 15), ks(17, (7,)), utc=True)[::-1])
    assert [(hm(b.ts), b.open, b.high, b.low, b.close, b.volume) for b in out] == ALL_5M


# ---- backtest.tools.user_conditions_study.resample15: anchor = the INDEX window's open of the day (09:15 + k x 15);
# every bucket; stamps in the open's time zone
def test_user_conditions_resample15_from_the_index_open():
    out = ucs.resample15(NORMAL, bars(at(NORMAL, 9, 15), ks(32, (20,))))
    assert [(hm(b.ts), b.open, b.high, b.low, b.close, b.volume) for b in out] == [
        ("09:15", 100.0, 116.0, 99.0, 114.5, 1200.0), ("09:30", 115.0, 131.0, 114.0, 129.5, 3240.0),
        ("09:45", 130.0, 133.0, 129.0, 131.5, 630.0)]


# ---- backtest.tools.strategy_matrix_study.series: n x 5-minute bars counted from each session's first 5-minute bar;
# a bucket needs n consecutive bars
def test_strategy_matrix_series_from_the_first_bar():
    five = [Bar(at(NORMAL, 9, 20) + 5 * i * ONE, 100.0 + i, 102.0 + i, 99.0 + i, 100.5 + i, 7.0) for i in range(7)
            if i != 4]
    d = sms.build_data(five, {NORMAL.isoformat()}, 1)
    s = sms.series(d, "15m")
    assert (s.o, s.h, s.l, s.c, s.end, s.sess) == ([100.0], [104.0], [99.0], [102.5], [2], [0])
    assert time(9, 20) == d.ts[0].time()
