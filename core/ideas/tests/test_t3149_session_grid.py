"""T-3149: every resampler and bar clock of the ideas service anchors on the day's real open (shared.session.grid_open).

Old code: bar_source.bucket_open and barcache._grid hard-coded 09:15 and pacing.next_bar_close used clock multiples, so
Muhurat Sun 8 Nov 2026 (continuous from 14:20: NSE/FAOP/76940, NSE/CMTR/76941) bucketed 15 minutes at 14:15, 14:30. A normal
day is unchanged to the second; a day of unknown times has no bucket (fails closed). Real session_schedule.yaml with a
pending day added in memory; fixed clock; no Kite."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest

import shared.session
from ideas import bar_source
from ideas.candles import IST, UTC, Candle
from ideas.ideas import barcache
from ideas.ideas.pacing import next_bar_close, seconds_to_next_pass
from shared.contracts.kite_history import SESSION_GRID_DIFFERS, SESSION_GRID_MATCH, known_grid_open, session_grid_check

MUHURAT = date(2026, 11, 8)
NORMAL = date(2026, 11, 6)
PENDING = date(2026, 11, 7)    # a Saturday: made a pending special session below


def at(day: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=IST)


@pytest.fixture
def pending_day():
    """The schedule with a special session whose timings are not notified yet."""
    sched = shared.session.load()
    shared.session.pin(replace(sched, pending_special=frozenset({PENDING.isoformat()})))
    yield
    shared.session.unpin()


def minute(start: datetime, price: float = 100.0) -> Candle:
    return Candle(start.astimezone(UTC), (start + timedelta(minutes=1)).astimezone(UTC), price, price + 1, price - 1, price,
                  10, True, "1m")


def minutes(day: date, hh: int, mm: int, n: int) -> list[Candle]:
    return [minute(at(day, hh, mm) + timedelta(minutes=i), 100.0 + i) for i in range(n)]


def opens(candles: list[Candle]) -> list[str]:
    return [c.open_time.astimezone(IST).strftime("%H:%M") for c in candles]


# ---- the day's open
def test_known_grid_open():
    assert known_grid_open(MUHURAT) == time(14, 20)
    assert known_grid_open(NORMAL) == time(9, 15)
    assert known_grid_open(date(2031, 6, 2)) == shared.session.grid_open(date(2031, 6, 2))   # no calendar yet: the era's grid


def test_a_pending_special_session_has_no_open(pending_day):
    assert known_grid_open(PENDING) is None


# ---- bar_source (our own resampling)
@pytest.mark.parametrize("ts, mins, want", [
    (at(MUHURAT, 14, 20), 15, "14:20"),    # old code: 14:15, before the market opened
    (at(MUHURAT, 14, 34), 15, "14:20"),
    (at(MUHURAT, 14, 35), 15, "14:35"),    # old code: 14:30
    (at(MUHURAT, 15, 14), 15, "15:05"),
    (at(MUHURAT, 14, 50), 60, "14:20"),    # old code: 14:15
    (at(MUHURAT, 14, 22), 5, "14:20"),     # 14:20 is on the 5-minute clock: unchanged
    (at(NORMAL, 9, 15), 15, "09:15"), (at(NORMAL, 15, 14), 15, "15:00"), (at(NORMAL, 10, 16), 60, "10:15"),
])
def test_bucket_open(ts, mins, want):
    assert bar_source.bucket_open(ts, mins).astimezone(IST).strftime("%H:%M") == want


def test_a_muhurat_session_resamples_from_its_open():
    bars = bar_source.resample(minutes(MUHURAT, 14, 20, 55), "15m", through=at(MUHURAT, 15, 20))
    assert opens(bars) == ["14:20", "14:35", "14:50", "15:05"]
    assert (bars[0].open, bars[0].close) == (100.0, 114.0)          # 14:20..14:34: the first bucket is whole, not 10 minutes
    assert bars[-1].close_time.astimezone(IST).strftime("%H:%M") == "15:20"


def test_the_clipped_last_bucket_waits_for_its_end():
    assert opens(bar_source.resample(minutes(MUHURAT, 14, 20, 55), "15m", through=at(MUHURAT, 15, 15))) == ["14:20", "14:35", "14:50"]


def test_a_normal_day_resamples_as_before():
    bars = bar_source.resample(minutes(NORMAL, 9, 15, 45), "15m", through=at(NORMAL, 10, 0))
    assert opens(bars) == ["09:15", "09:30", "09:45"]


def test_an_unknown_day_has_no_bucket(pending_day, caplog):
    with pytest.raises(bar_source.UnknownSessionGrid):
        bar_source.bucket_open(at(PENDING, 11, 0), 15)
    bars = minutes(PENDING, 11, 0, 30) + minutes(NORMAL, 9, 15, 15)
    with caplog.at_level("WARNING"):
        out = bar_source.resample(bars, "15m", through=at(PENDING, 12, 0))
    assert [c.open_time.astimezone(IST).date() for c in out] == [NORMAL]
    assert "bar_grid_unknown_day" in caplog.text and PENDING.isoformat() in caplog.text


def test_a_day_of_unknown_times_goes_to_history_not_the_engine(pending_day):
    import asyncio

    class Engine:
        async def minute_bars(self, *a, **k):
            raise AssertionError("no engine read for a bucket that cannot be anchored")
    assert asyncio.run(bar_source._engine_part(Engine(), None, 1, "15m", at(PENDING, 11, 0), at(PENDING, 12, 0))) is None


# ---- barcache (what a pass asks for)
@pytest.mark.parametrize("interval, now, closed, end", [
    ("15m", at(MUHURAT, 14, 35, 5), at(MUHURAT, 14, 20), at(MUHURAT, 14, 34, 59)),   # old code: 14:15, 14:29:59
    ("15m", at(MUHURAT, 14, 34, 59), at(MUHURAT, 14, 5), at(MUHURAT, 14, 19, 59)),   # the first bar is still forming
    ("60m", at(MUHURAT, 15, 20, 5), at(MUHURAT, 14, 20), at(MUHURAT, 15, 19, 59)),
    ("15m", at(NORMAL, 10, 16), at(NORMAL, 10, 0), at(NORMAL, 10, 14, 59)),
    ("60m", at(NORMAL, 10, 16), at(NORMAL, 9, 15), at(NORMAL, 10, 14, 59)),
])
def test_barcache_grid(interval, now, closed, end):
    assert barcache.last_completed_open(interval, now) == closed
    assert barcache.completed_end(interval, now) == end


def test_barcache_first_open_follows_the_days_grid():
    assert barcache.first_open_from("15m", at(MUHURAT, 14, 21)) == at(MUHURAT, 14, 35)
    assert barcache.first_open_from("15m", at(MUHURAT, 14, 20)) == at(MUHURAT, 14, 20)
    assert barcache.first_open_from("15m", at(NORMAL, 10, 16)) == at(NORMAL, 10, 30)


def test_barcache_counts_no_bar_of_an_unknown_day_and_asks_for_none(pending_day):
    import asyncio
    now = at(PENDING, 11, 7)
    assert barcache.completed_end("15m", now) < at(PENDING, 0, 0)
    assert barcache.first_open_from("15m", now) == now

    async def read(*a):
        raise AssertionError("no read of a day of unknown times")
    assert asyncio.run(barcache.read_closed(read, 1, "15m", at(PENDING, 9, 0), now)) == []


# ---- pacing (when a pass runs)
@pytest.mark.parametrize("now, mins, want", [
    (at(MUHURAT, 14, 21), 15, at(MUHURAT, 14, 35)),    # old code: 14:30
    (at(MUHURAT, 14, 35), 15, at(MUHURAT, 14, 50)),
    (at(MUHURAT, 14, 22), 5, at(MUHURAT, 14, 25)),
    (at(MUHURAT, 14, 22, 30), 1, at(MUHURAT, 14, 23)),
    (at(NORMAL, 10, 0), 1, at(NORMAL, 10, 1)), (at(NORMAL, 10, 3), 5, at(NORMAL, 10, 5)), (at(NORMAL, 10, 14), 15, at(NORMAL, 10, 15)),
])
def test_next_bar_close(now, mins, want):
    assert next_bar_close(now, mins) == want


def test_a_pass_waits_for_the_muhurat_close():
    assert seconds_to_next_pass(at(MUHURAT, 14, 34), 15, 5.0) == 65.0


def test_pacing_keeps_the_clock_on_an_unknown_day(pending_day):
    assert next_bar_close(at(PENDING, 11, 7), 15) == at(PENDING, 11, 15)


def test_a_normal_day_is_byte_identical_to_the_old_rules_all_day():
    """Every second of a regular day against the old formulas (09:15 literal; clock multiples)."""
    def old_bucket(ts, mins):
        local = ts.astimezone(IST)
        anchor = local.replace(hour=9, minute=15, second=0, microsecond=0)
        step = timedelta(minutes=mins)
        return (anchor + step * ((local - anchor) // step)).astimezone(UTC)

    def old_close(now, mins):
        local = now.astimezone(IST)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        step = 60 * mins
        return midnight + timedelta(seconds=(int((local - midnight).total_seconds() // step) + 1) * step)

    def old_last(interval, now):
        anchor = now.replace(hour=9, minute=15, second=0, microsecond=0)
        step = timedelta(minutes=barcache.INTERVAL_MINUTES[interval])
        return anchor + step * ((now - anchor) // step) - step

    for offset in range(0, 86400, 37):
        now = at(NORMAL, 0, 0) + timedelta(seconds=offset)
        for mins in (5, 15):
            assert bar_source.bucket_open(now, mins) == old_bucket(now, mins)
        for mins in (1, 5, 15):
            assert next_bar_close(now, mins) == old_close(now, mins)
        for interval in barcache.INTERVAL_MINUTES:
            assert barcache.last_completed_open(interval, now) == old_last(interval, now)


# ---- what Kite sent for a special session (kept as sent; only labelled)
def test_the_sunday_check_says_which_grid_kite_is_on():
    naive = lambda hh, mm: datetime(2026, 11, 8, hh, mm)   # noqa: E731
    on = session_grid_check("15minute", [naive(14, 20), naive(14, 35)])
    assert (on["verdict"], on["session_open"], on["first_bar"]) == (SESSION_GRID_MATCH, "14:20", "14:20")
    off = session_grid_check("15minute", [naive(14, 15), naive(14, 30)])
    assert (off["verdict"], off["first_bar"]) == (SESSION_GRID_DIFFERS, "14:15")
    assert session_grid_check("15minute", [naive(14, 30), naive(14, 45)])["verdict"] == SESSION_GRID_DIFFERS
    assert session_grid_check("15minute", [datetime(2026, 11, 6, 9, 15)]) is None     # a normal day: nothing to check
    assert session_grid_check("15minute", []) is None
    assert session_grid_check("day", [naive(0, 0)]) is None


def test_t3162_confirmation_buckets_from_the_real_open():
    from ideas.ideas import confirmation
    from ideas.ideas.series import Bar

    def ones(day, hh, mm, n):
        return [Bar(at(day, hh, mm) + timedelta(minutes=i), 100.0, 101.0, 99.0, 100.0, 1.0) for i in range(n)]
    clock = lambda bars: [b.ts.strftime("%H:%M") for b in bars]   # noqa: E731
    assert clock(confirmation.bucket_bars(ones(MUHURAT, 14, 20, 30), at(MUHURAT, 14, 50), 15)) == ["14:20", "14:35"]
    assert clock(confirmation.bucket_bars(ones(NORMAL, 9, 15, 30), at(NORMAL, 9, 45), 15)) == ["09:15", "09:30"]


def test_t3162_confirmation_has_no_bars_on_a_day_of_unknown_times(pending_day):
    from ideas.ideas import confirmation
    from ideas.ideas.series import Bar
    bars = [Bar(at(PENDING, 10, i), 100.0, 101.0, 99.0, 100.0, 1.0) for i in range(10)]
    assert confirmation.bucket_bars(bars, at(PENDING, 11, 0), 5) == []
