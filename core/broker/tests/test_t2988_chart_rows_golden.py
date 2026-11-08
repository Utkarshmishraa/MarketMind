"""T-2988: golden rows of the server chart's stream tail (chart_stream_tail.chart_rows) and of market-data's bar clock
(shared.contracts.kite_history.last_bar_open), fixed before both became calls of the one resampler
(shared.contracts.engine_bars). Anchor: shared.session.grid_open (the session grid); day bars at midnight; a bucket is
built from the minutes that traded; an index shows no volume. SIMULATED minutes; real session schedule; no network."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from shared.contracts.engine_bars import MinuteRow
from shared.contracts.kite_history import last_bar_open
from src.services import chart_stream_tail as tail

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
NORMAL = date(2026, 11, 4)
MUHURAT = date(2026, 11, 8)
ONE = timedelta(minutes=1)


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def rows(start: datetime, ks: list[int]) -> list[MinuteRow]:
    return [MinuteRow((start + k * ONE).astimezone(UTC), 100.0 + k, 102.0 + k, 99.0 + k, 100.5 + k, 10 * (k + 1))
            for k in ks]


def test_chart_rows_on_the_session_grid():
    minutes = rows(at(NORMAL, 9, 15), [k for k in range(17) if k != 7])[::-1]
    out = tail.chart_rows(minutes, "5minute", index=False)
    assert [(r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"]) for r in out] == [
        ("2026-11-04T09:15:00+05:30", 100.0, 106.0, 99.0, 104.5, 150),
        ("2026-11-04T09:20:00+05:30", 105.0, 111.0, 104.0, 109.5, 320),
        ("2026-11-04T09:25:00+05:30", 110.0, 116.0, 109.0, 114.5, 650),
        ("2026-11-04T09:30:00+05:30", 115.0, 118.0, 114.0, 116.5, 330)]      # the forming bucket is shown
    assert out[0]["time"] == int(at(NORMAL, 9, 15).timestamp())
    assert {r["volume"] for r in tail.chart_rows(minutes, "5minute", index=True)} == {0}


def test_chart_rows_muhurat_and_day():
    out = tail.chart_rows(rows(at(MUHURAT, 14, 20), list(range(30))), "15minute", index=False)
    assert [r["date"][11:16] for r in out] == ["14:20", "14:35"]
    day = tail.chart_rows(rows(at(NORMAL, 9, 15), list(range(30))), "day", index=False)
    assert [(r["date"], r["open"], r["close"], r["volume"]) for r in day] == [
        ("2026-11-04T00:00:00+05:30", 100.0, 129.5, 4650)]


def test_last_bar_open_naive_ist_on_the_session_grid():
    assert last_bar_open("15minute", at(MUHURAT, 14, 34)) == datetime(2026, 11, 8, 14, 20)
    assert last_bar_open("60minute", at(NORMAL, 10, 16).astimezone(UTC)) == datetime(2026, 11, 4, 10, 15)
    assert last_bar_open("minute", datetime(2026, 11, 4, 9, 17, 42)) == datetime(2026, 11, 4, 9, 17)
    assert last_bar_open("day", at(NORMAL, 13, 5)) == datetime(2026, 11, 4)
    assert last_bar_open("5minute", datetime(2026, 11, 4, 9, 14)) == datetime(2026, 11, 4, 9, 10)   # before the open
