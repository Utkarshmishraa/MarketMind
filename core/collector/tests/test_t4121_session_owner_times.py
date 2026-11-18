"""T-4121: the collector's bar grid, its 5-minute bucket test and the engine's idle time read the session owner
(shared.session, config/session_schedule.yaml), never a copied 09:15 / 15:40. Fixed dates, no wall clock: the same
behaviour as before today, and the era's own times from 7 Dec 2026 (SEBI CAS review: F&O to 15:45)."""
from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

import pytest

import shared.session
from collector import bars, variants
from collector.bars import IST
from collector.service import at_time
from collector.types import Bar

TODAY = date(2026, 11, 19)        # era NSE-CAS-2026-09
CAS2 = date(2026, 12, 8)          # era NSE-CAS-2026-12 (CAS 2.0)
PRE_CAS = date(2026, 7, 28)       # era NSE-PRE-CAS
MUHURAT = date(2026, 11, 8)       # a served special session, continuous from 14:20
CONFIG = Path(__file__).resolve().parents[2] / "config" / "signal_engine.yaml"


@pytest.fixture(autouse=True)
def real_schedule():
    bars.use_schedule(None)
    yield
    bars.use_schedule(None)


def bar(day: date, hh: int, mm: int, close: float = 100.0) -> Bar:
    return Bar("NIFTY", "1m", datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST), close, close + 1, close - 1,
               close, 10, "TICKS", 1, True)


def test_the_grid_anchor_is_the_regular_open_in_every_era_and_ignores_a_special_session():
    for day in (PRE_CAS, TODAY, CAS2, MUHURAT):
        assert shared.session.bar_grid_anchor(day) == time(9, 15)
        assert bars.bucket_grid(day) == datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    assert shared.session.grid_open(MUHURAT) == time(14, 20)     # the session open moves; the candle grid does not


def test_the_grid_follows_the_schedule_not_a_literal():
    """A schedule whose regular open is 09:30 moves the grid (it was a module constant of 09:15)."""
    real = shared.session.load()
    era = real.era_of(TODAY)
    moved = {seg: {**body, "continuous": (time(9, 30), body["continuous"][1])} for seg, body in era.segments.items()}
    fake = shared.session.Schedule(eras=(shared.session.Era(**{**era.__dict__, "segments": moved}),),
                                   holidays=real.holidays)
    bars.use_schedule(fake)
    assert bars.bucket_grid(TODAY).time() == time(9, 30)
    assert bars.tf_open(datetime(2026, 11, 19, 9, 44, tzinfo=IST), "15m").time() == time(9, 30)


def test_grid_note_is_unchanged():
    assert bars.grid_note(TODAY) is None
    note = bars.grid_note(MUHURAT)
    assert note["open"] == "14:20" and note["off_grid"] == ["15m", "60m"]


def test_bucket_opens_and_aggregates_across_two_eras_are_on_each_dates_grid():
    assert bars.tf_open(datetime(2026, 11, 19, 10, 14, tzinfo=IST), "60m").time() == time(9, 15)
    assert bars.tf_open(datetime(2026, 12, 8, 15, 44, tzinfo=IST), "15m").time() == time(15, 30)
    ones = [bar(TODAY, 9, 15 + i) for i in range(10)] + [bar(CAS2, 9, 15 + i) for i in range(10)]
    five = bars.aggregate(ones, "5m")
    assert [b.ts_open.astimezone(IST).strftime("%m-%d %H:%M") for b in five] == \
        ["11-19 09:15", "11-19 09:20", "12-08 09:15", "12-08 09:20"]
    assert all(b.complete for b in five)


def test_the_five_minute_close_test_reads_the_grid():
    assert variants._closes_five_minute_bar(bar(TODAY, 9, 19))
    assert variants._closes_five_minute_bar(bar(CAS2, 15, 44))
    assert not variants._closes_five_minute_bar(bar(TODAY, 9, 20))
    assert not hasattr(variants, "SESSION_FIVE_ANCHOR")


def test_engine_idle_after_is_the_fo_close_of_the_days_era():
    import yaml
    idle = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["sessions"]["idle_after"]
    assert idle == "FO.close"
    assert at_time(idle, TODAY) == datetime(2026, 11, 19, 15, 40, tzinfo=IST)     # as the old "15:40"
    assert at_time(idle, CAS2) == datetime(2026, 12, 8, 15, 45, tzinfo=IST)       # CAS 2.0: F&O trades to 15:45
    assert at_time(idle, PRE_CAS) == datetime(2026, 7, 28, 15, 30, tzinfo=IST)
