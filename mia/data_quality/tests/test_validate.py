"""DF-2 data-quality states. Synthetic candles only; session times come from config/session_schedule.yaml."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from data_quality import candle_quality, quote_quality, series_report, split_valid
from data_quality.validate import parse_kite_ts

IST = timezone(timedelta(hours=5, minutes=30))
T = datetime(2026, 10, 14, 9, 15, tzinfo=IST)


def test_valid_candle_and_index_zero_volume_are_valid():
    assert candle_quality(T, 100, 101, 99, 100.5, 1200).state == "VALID"
    assert candle_quality(T, 100, 101, 99, 100.5, 0, kind="INDEX").state == "VALID"


def test_impossible_or_misplaced_candles_are_suspect_with_reasons():
    assert candle_quality(T, 100, 99, 101, 100, 5).state == "SUSPECT"                  # high below low
    assert candle_quality(T, 0, 1, 0, 1, 5).reasons == ("non-positive or non-finite price",)
    assert "outside the session" in candle_quality(T.replace(hour=8, minute=0), 1, 1, 1, 1, 1).reasons[0]
    late = candle_quality(T.replace(hour=15, minute=20), 1, 1, 1, 1, 1, kind="STOCK")    # CAS era: stocks end 15:15
    assert late.state == "SUSPECT" and "outside the session" in late.reasons[0]
    assert "not aligned" in candle_quality(T.replace(minute=17), 1, 1, 1, 1, 1, interval_minutes=5).reasons[0]
    jump = candle_quality(T, 150, 150, 150, 150, 1, prev_close=100.0)
    assert jump.state == "SUSPECT" and "moved" in jump.reasons[0]


def test_unknown_schedule_year_is_never_guessed():
    q = candle_quality(datetime(1999, 1, 4, 10, 0, tzinfo=IST), 1, 1, 1, 1, 1)
    assert q.state == "SUSPECT" and "no verified session schedule" in q.reasons[0]


def test_split_valid_keeps_last_duplicate_and_reports_every_refusal():
    rows = [["2026-10-14T09:15:00+0530", 100, 101, 99, 100, 10],
            ["2026-10-14T09:15:00+0530", 100, 101, 99, 100.5, 12],        # re-fetch replaces
            ["2026-10-14T09:16:00+0530", 100, 99, 101, 100, 5],           # impossible
            ["garbage", 1, 1, 1, 1, 1]]
    kept, refused = split_valid(rows)
    assert kept == [["2026-10-14T09:15:00+0530", 100, 101, 99, 100.5, 12]]
    assert len(refused) == 2 and all(r["reasons"] for r in refused)


def test_series_report_marks_missing_minutes_against_the_schedule():
    stamps = [T + timedelta(minutes=i) for i in range(360)]               # 09:15..15:14 = full CAS-era stock day
    full = series_report(stamps, kind="STOCK")
    assert full["incomplete_sessions"] == 0
    holed = series_report([s for s in stamps if s.minute != 30 or s.hour != 10], kind="STOCK")
    day = holed["by_session"]["2026-10-14"]
    assert day["state"] == "INCOMPLETE" and day["missing"] == 1 and day["first_missing"] == ["10:30"]


def test_quote_states():
    now = T + timedelta(seconds=30)
    assert quote_quality(T + timedelta(seconds=25), now, 100.0).state == "VALID"
    assert quote_quality(T, now, 100.0).state == "DELAYED"
    assert quote_quality(None, now, 100.0).state == "UNAVAILABLE"
    assert quote_quality(T - timedelta(minutes=10), now, 100.0).state == "UNAVAILABLE"


def test_kite_timestamp_formats():
    assert parse_kite_ts("2026-10-14T09:15:00+0530") == T
    assert parse_kite_ts("2026-10-14T09:15:00+05:30") == T
