"""T-2988: the one 1m -> N-minute resampler (shared.contracts.engine_bars.resample / bucket_open) and its edge rules.

Old code: the same bucket maths lived in about 15 places with four anchors (session open, known session open, fetch
start, clock) plus first-bar grids; these tests did not exist (the functions did not). Real session_schedule.yaml
(MUHURAT Sun 8 Nov 2026 opens 14:20), a pending day pinned in memory; no clock, no network."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple

import pytest

import shared.session
from shared.contracts import engine_bars as eb
from shared.contracts.kite_history import known_grid_open

IST = shared.session.IST
UTC = timezone.utc
NORMAL, MUHURAT, PENDING = date(2026, 11, 4), date(2026, 11, 8), date(2026, 11, 7)
ONE = timedelta(minutes=1)


class Row(NamedTuple):
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def row(t: datetime, price: float = 100.0, volume: float | None = 10) -> Row:
    return Row(t, price, price + 1, price - 1, price + 0.5, volume)


def hm(t: datetime) -> str:
    return t.astimezone(IST).strftime("%H:%M")


@pytest.fixture
def pending_day():
    shared.session.pin(replace(shared.session.load(), pending_special=frozenset({PENDING.isoformat()})))
    yield
    shared.session.unpin()


@pytest.mark.parametrize("anchor, want", [(eb.SESSION_GRID, "14:20"), (eb.KNOWN_SESSION, "14:20"),
                                          (eb.FETCH_START, "14:20"), (eb.CLOCK, "14:30")])
def test_each_anchor_on_a_session_that_opens_off_the_clock(anchor, want):
    assert hm(eb.bucket_open(at(MUHURAT, 14, 34), 15, anchor)) == want


def test_an_explicit_datetime_anchor_counts_from_that_instant():
    assert eb.bucket_open(at(NORMAL, 9, 31), 5, at(NORMAL, 9, 17)) == at(NORMAL, 9, 27)
    assert eb.bucket_open(at(NORMAL, 9, 16), 5, at(NORMAL, 9, 17)) == at(NORMAL, 9, 12)   # before it: floor, not 0


def test_the_anchors_differ_only_where_their_rules_do(pending_day):
    with pytest.raises(ValueError):
        eb.bucket_open(at(NORMAL, 9, 20), 15, "nine_fifteen")
    with pytest.raises(ValueError):
        eb.bucket_open(at(NORMAL, 9, 20), 0, eb.CLOCK)
    assert eb.bucket_open(at(PENDING, 11, 7), 15, eb.KNOWN_SESSION) is None        # no honest grid: no bucket
    assert hm(eb.bucket_open(at(PENDING, 11, 7), 15, eb.SESSION_GRID)) == "11:00"  # the era's 09:15 grid
    day = date(1990, 1, 2)                                                       # no era: fetch_start is 00:00
    assert known_grid_open(day) is None
    assert eb.bucket_open(at(day, 9, 20), 7, eb.FETCH_START) == eb.bucket_open(at(day, 9, 20), 7, eb.CLOCK)


def test_the_bucket_keeps_the_callers_time_zone_and_naive_is_ist_wall_time():
    utc = eb.bucket_open(at(NORMAL, 9, 22).astimezone(UTC), 5, eb.SESSION_GRID)
    assert utc.tzinfo == UTC and utc == at(NORMAL, 9, 20)
    assert eb.bucket_open(datetime(2026, 11, 8, 14, 34), 15, eb.SESSION_GRID) == datetime(2026, 11, 8, 14, 20)


def test_resample_folds_ohlcv_partial_and_forming_buckets():
    rows = [row(at(NORMAL, 9, 15) + k * ONE, 100.0 + k) for k in range(12) if k != 2]
    out = eb.resample(rows[::-1], 5, eb.SESSION_GRID)           # input order is kept inside a bucket
    assert [(hm(b.at), b.open, b.close, b.volume, len(b.rows)) for b in out] == [
        ("09:15", 104.0, 100.5, 40, 4), ("09:20", 109.0, 105.5, 50, 5), ("09:25", 111.0, 110.5, 20, 2)]
    out = eb.resample(rows, 5, eb.SESSION_GRID, through=at(NORMAL, 9, 25))
    assert [(hm(b.at), b.open, b.high, b.low, b.close) for b in out] == [("09:15", 100.0, 105.0, 99.0, 104.5),
                                                                        ("09:20", 105.0, 110.0, 104.0, 109.5)]
    whole = eb.resample(rows, 5, eb.SESSION_GRID, row_step=ONE)  # every minute present: only 09:20
    assert [hm(b.at) for b in whole] == ["09:20"]


def test_resample_drops_a_day_without_a_grid_and_counts_a_missing_volume_as_zero(pending_day):
    rows = [row(at(PENDING, 11, 0) + k * ONE) for k in range(5)] + [row(at(NORMAL, 9, 15), volume=None)]
    out = eb.resample(rows, 5, eb.KNOWN_SESSION)
    assert [(b.at, b.volume) for b in out] == [(at(NORMAL, 9, 15), 0)]
    assert eb.resample([], 5, eb.CLOCK) == []
